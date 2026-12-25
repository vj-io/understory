"""The model client against the real SDK. Only the network is faked, one level below the SDK: `Api` answers with the
status codes, headers and bodies the API documents, and refuses what the API refuses."""
import json
import logging
import threading
import time
from types import SimpleNamespace

import httpx2
import pytest
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError
from sqlalchemy import text

from understory.config import settings
from understory.domain import models
from understory.llm import client, smoke
from understory.workflow.context import ToolUnavailable
from understory.workflow.supervisor import Deferred


def message(answer=None, stop="tool_use", tokens=(2095, 503), cached=0, **extra) -> httpx2.Response:
    """A Messages API reply as documented: a thinking block first, then the call to `submit` or plain text."""
    block = {"type": "text", "text": "Here you are."} if answer is None else \
        {"type": "tool_use", "id": "toolu_01A09q90qw90lq917835lq9", "name": "submit", "input": answer}
    return httpx2.Response(200, headers={"request-id": "req_ok"}, json={
        "id": "msg_013Zva2CMHLNnXjNJJKqJ2EF", "type": "message", "role": "assistant", "model": "claude-sonnet-5-6",
        "content": [{"type": "thinking", "thinking": "", "signature": "EqQBCgIYAhIM"}, block],
        "stop_reason": stop, "stop_sequence": None, "stop_details": None, "container": None,
        "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1], "cache_creation_input_tokens": 0,
                  "cache_read_input_tokens": cached, "service_tier": "standard", "server_tool_use": None,
                  "cache_creation": {"ephemeral_1h_input_tokens": 0, "ephemeral_5m_input_tokens": 0}}} | extra)


def error(status: int, kind: str, text: str = "no", **headers) -> httpx2.Response:
    return httpx2.Response(status, headers={"request-id": "req_bad"} | {k.replace("_", "-"): v for k, v in
                                                                       headers.items()},
                           json={"type": "error", "error": {"type": kind, "message": text}, "request_id": "req_bad"})


REQUEST = TypeAdapter(MessageCreateParamsNonStreaming)      # the SDK's own description of a valid request


def well_formed(body: dict) -> bool:
    def read(x):                                            # pydantic checks an Iterable only while it is read
        return [read(v) for v in (x.values() if isinstance(x, dict) else x)] \
            if hasattr(x, "__iter__") and not isinstance(x, str) else x
    try:
        read(REQUEST.validate_python(body))
    except ValidationError:
        return False
    return set(body) <= set(MessageCreateParamsNonStreaming.__annotations__) | {"provider"}


class Api:
    """`script` holds what to answer, in order: a response, an exception to raise, or a function of the request body.
    `otherwise` answers when the script is empty."""

    def __init__(self):
        self.script, self.bodies, self.requests = [], [], []
        self.otherwise = None

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.read())
        self.requests.append(request)
        self.bodies.append(body)
        if not well_formed(body):
            return error(400, "invalid_request_error", "malformed request")
        if body["model"].startswith("claude-sonnet-5") and body["tool_choice"]["type"] in ("any", "tool"):
            return error(400, "invalid_request_error", "tool_choice forces tool use")
        if {"temperature", "top_p", "top_k"} & set(body):
            return error(400, "invalid_request_error", "sampling parameters are not supported")
        answer = self.script.pop(0) if self.script or not self.otherwise else self.otherwise
        if callable(answer):
            answer = answer(body)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def api(db, monkeypatch):
    fake = Api()
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", lambda self, request: fake.handle(request))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://model.invalid")
    monkeypatch.setattr(client, "_failures", 0)
    monkeypatch.setattr(client, "_open_until", 0.0)
    caches = (settings, client._client, client._slots)
    for c in caches:
        c.cache_clear()
    yield fake
    for c in caches:
        c.cache_clear()


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    crop: str
    rows: int


GOOD = {"crop": "coffee", "rows": 3}


def ask(**kw):
    return client.submit(**{"plot_id": None, "agent": "scout", "model": "claude-sonnet-5-6", "system": "Be brief.",
                            "content": [{"type": "text", "text": "PRIVATE-ROW"}], "schema": Answer} | kw)


def test_the_fake_refuses_what_the_api_refuses(api):
    """Positive control: every other test here relies on it."""
    good = {"model": "claude-sonnet-5-6", "max_tokens": 9, "tool_choice": {"type": "auto"},
            "messages": [{"role": "user", "content": "x"}]}
    for bad in ({"tool_choice": {"type": "tool", "name": "submit"}}, {"temperature": 0}, {"bogus": 1},
                {"messages": [{"role": "user", "content": ["x"]}]}, {"output_config": {"effort": "lots"}}):
        assert api.handle(httpx2.Request("POST", "http://x", json=good | bad)).status_code == 400
    api.script = [message(GOOD)]
    assert api.handle(httpx2.Request("POST", "http://x", json=good)).status_code == 200


def rows(db):
    with db.tx() as c:
        return [tuple(r) for r in c.execute(text(
            "SELECT outcome, retries, input_tokens, output_tokens FROM llm_calls ORDER BY id"))]


# ---------------------------------------------------------------- the request and a good reply ----

def test_answer_is_validated_and_the_call_recorded(db, api, caplog):
    caplog.set_level(logging.INFO)
    api.script = [message(GOOD, cached=600)]
    assert ask() == Answer(crop="coffee", rows=3)
    assert "scout claude-sonnet-5-6: ok, 2695 tokens in (600 from cache), 503 out" in caplog.text
    assert rows(db) == [("ok", 0, 2695, 503)]               # cached tokens count towards the plot's budget


def test_request_uses_the_configured_key_and_gateway_and_caches_the_system_prompt(api):
    api.script = [message(GOOD)]
    ask()
    assert str(api.requests[0].url) == "http://model.invalid/v1/messages"
    assert api.requests[0].headers["authorization"] == "Bearer test-key-not-real"
    body = api.bodies[0]
    assert body["system"] == [{"type": "text", "text": "Be brief.", "cache_control": {"type": "ephemeral"}}]
    assert [t["name"] for t in body["tools"]] == ["submit"] and body["tools"][0]["strict"] is True
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "PRIVATE-ROW"}]}]


def test_openrouter_keeps_strict_tools_and_sends_growers_data_to_anthropic_only(api, monkeypatch):
    api.script = [message(GOOD), message(GOOD)]
    ask()
    assert "provider" not in api.bodies[0] and "x-anthropic-beta" not in api.requests[0].headers
    monkeypatch.setattr(settings(), "anthropic_base_url", "https://openrouter.ai/api")
    ask()
    assert api.requests[1].headers["x-anthropic-beta"] == "structured-outputs-2025-11-13"
    assert api.bodies[1]["provider"] == {"only": ["anthropic"], "data_collection": "deny"}


def closed(schema) -> bool:
    """Whether every object in a JSON schema refuses unknown keys, as the API demands of a strict tool."""
    if isinstance(schema, list):
        return all(map(closed, schema))
    if not isinstance(schema, dict):
        return True
    return (schema.get("type") != "object" or schema.get("additionalProperties") is False) \
        and all(map(closed, schema.values()))


@pytest.mark.parametrize("schema", [models.IntakeOutput, models.RepairPlan, models.LandRecordExtraction,
                                    models.PhotoAssessment, models.AdjudicationNarrative, models.ChallengeReport,
                                    models.OutreachMessage, models.FarmerReplyParse])
def test_contracts_go_out_as_strict_tools(schema):
    tool = client._tool(schema)
    assert tool["strict"] is True and closed(tool["input_schema"])


def test_scout_arguments_survive_because_that_contract_is_not_strict(api):
    """A strict schema has no way to say "any keys": the arguments would silently come back empty."""
    plan = {"requests": [{"tool": "s2_timeseries", "args": {"widen_months": 1}, "why": "cloud"}], "done": False}
    api.script = [message(plan)]
    assert ask(schema=models.EvidencePlan).requests[0].args == {"widen_months": 1}
    tool = api.bodies[0]["tools"][0]
    assert "strict" not in tool
    assert tool["input_schema"]["$defs"]["EvidenceRequest"]["properties"]["args"]["additionalProperties"] is True


# ---------------------------------------------------------------- replies that cannot be used ----

def test_invalid_reply_is_repaired_once_with_the_reason(db, api):
    api.script = [message({"crop": "coffee", "rows": "OOPS"}), message(GOOD)]
    assert ask().rows == 3
    first, second = (b["messages"][0]["content"] for b in api.bodies)
    assert second[:1] == first and "rows: Input should be a valid integer" in second[1]["text"]
    assert [r[:2] for r in rows(db)] == [("schema_repair", 0), ("ok", 1)]


def test_two_invalid_replies_fail_without_quoting_them(db, api):
    api.script = [message({"crop": "coffee", "rows": "OOPS"})] * 2
    with pytest.raises(client.ModelOutputError, match="rows: Input should be a valid integer") as e:
        ask()
    assert "OOPS" not in str(e.value) and len(api.bodies) == 2
    assert [r[:2] for r in rows(db)] == [("schema_repair", 0), ("schema_fail", 1)]


def test_our_own_check_is_repaired_and_then_fails_the_same_way(db, api):
    def check(a):
        return [f"the crop {a.crop} is not grown here"] if a.crop != "coffee" else []
    api.script = [message(GOOD | {"crop": "tulips"}), message(GOOD)]
    assert ask(check=check).crop == "coffee"
    assert "the crop tulips is not grown here" in api.bodies[1]["messages"][0]["content"][1]["text"]
    api.script = [message(GOOD | {"crop": "tulips"})] * 2
    with pytest.raises(client.ModelOutputError) as e:
        ask(check=check)
    assert "tulips" not in str(e.value) and e.value.problems == ["the crop tulips is not grown here"]


@pytest.mark.parametrize("reply, reason", [
    (message(GOOD, stop="max_tokens"), "cut off at the length limit"),
    (message(stop="refusal", stop_details={"type": "refusal", "category": "bio", "explanation": "x"}), "refused.*bio"),
    (message(stop="refusal"), "refused"),
    (message(stop="end_turn"), "not a finished call.*end_turn"),
    (message(GOOD, stop="schema_enforcement_failed"), "not a finished call.*schema_enforcement_failed"),
])
def test_unfinished_and_refused_replies_are_failures(db, api, reply, reason):
    """A cut-off call can still parse, and would then be a wrong answer that looks right."""
    api.script = [reply, reply]
    with pytest.raises(client.ModelOutputError, match=reason):
        ask()
    assert [r[0] for r in rows(db)] == ["schema_repair", "schema_fail"]


# ---------------------------------------------------------------- the API is not answering ----

@pytest.mark.parametrize("header, expected", [({"retry_after": "17"}, 17), ({}, None), ({"retry_after": "soon"}, None),
                                              ({"retry_after": "999999"}, client.MAX_RETRY_AFTER_S)])
def test_rate_limit_is_handed_to_the_supervisor_without_sleeping(db, api, monkeypatch, header, expected):
    monkeypatch.setattr(time, "sleep", lambda s: pytest.fail(f"slept {s} s while holding a worker"))
    api.script = [error(429, "rate_limit_error", **header)]
    with pytest.raises(client.ModelUnavailable) as e:
        ask()
    assert e.value.retry_after == expected and len(api.bodies) == 1
    assert rows(db) == [("rate_limited", 0, 0, 0)]


@pytest.mark.parametrize("answer", [
    error(529, "overloaded_error"), error(500, "api_error"), error(504, "timeout_error"),
    error(401, "authentication_error"), httpx2.ReadTimeout("slow"), httpx2.ConnectError("refused"),
    httpx2.Response(200, headers={"content-type": "text/html"}, text="<html>gateway login</html>")])
def test_no_answer_is_one_call_and_one_error_row(db, api, answer):
    api.script = [answer]
    with pytest.raises(client.ModelUnavailable) as e:
        ask()
    assert len(api.bodies) == 1 and rows(db) == [("error", 0, 0, 0)] and e.value.retry_after is None
    assert isinstance(e.value, ToolUnavailable)             # an outage, which the Supervisor waits out for longer


def test_a_refused_request_is_our_bug_and_leaves_the_breaker_alone(db, api):
    api.script = [error(400, "invalid_request_error", "bad field near PRIVATE-ROW")] * 6
    for _ in range(6):
        with pytest.raises(client.ModelRequestError) as e:
            ask()
    assert "PRIVATE-ROW" not in str(e.value) and "PRIVATE-ROW" in e.value.detail
    assert client.breaker_state() == "closed" and rows(db)[0][0] == "error"


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(client, "time", SimpleNamespace(monotonic=lambda: now[0]))
    return now


def fail(times):
    for _ in range(times):
        with pytest.raises(client.ModelUnavailable):
            ask()


def test_breaker_opens_after_five_failures_and_closes_after_a_minute(api, clock):
    api.script = [error(529, "overloaded_error")] * 5
    fail(4)
    assert client.breaker_state() == "closed"
    fail(1)
    assert client.breaker_state() == "open"
    clock[0] += 20
    with pytest.raises(Deferred) as e:
        ask()
    assert e.value.delay_s == 40 and len(api.bodies) == 5   # nothing was sent
    clock[0] += 41
    assert client.breaker_state() == "closed"
    api.script = [error(529, "overloaded_error")]
    fail(1)                                                 # still down: one failed probe is enough
    assert client.breaker_state() == "open"
    clock[0] += 61
    api.script = [message(GOOD)] + [error(529, "overloaded_error")] * 4
    ask()
    fail(4)                                                 # an answer starts the count again
    assert client.breaker_state() == "closed"


# ---------------------------------------------------------------- limits ----

@pytest.fixture
def plot(db):
    with db.tx() as c:
        return db.create_plot(c, db.create_cohort(c, "Test", "kodagu", "coffee", 1), {"fields": {}}, "IN", "coffee")


def test_budget_is_checked_before_each_call(api, plot, monkeypatch):
    monkeypatch.setenv("PLOT_TOKEN_BUDGET", "2500")
    settings.cache_clear()
    api.script = [message({"crop": "coffee"})]              # 2598 tokens, and it needs a repair
    with pytest.raises(client.BudgetExhausted):
        ask(plot_id=plot)
    with pytest.raises(client.BudgetExhausted):
        ask(plot_id=plot)
    assert len(api.bodies) == 1


def test_concurrent_calls_are_capped(api, monkeypatch):
    monkeypatch.setenv("LLM_MAX_CONCURRENCY", "2")
    settings.cache_clear()
    client._slots()
    active, seen, lock, pair = [0], [], threading.Lock(), threading.Barrier(2)

    def slow(body):
        with lock:
            active[0] += 1
            seen.append(active[0])
        pair.wait(20)                                       # two do run at once, however slow the machine is
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return message(GOOD)

    api.script = [slow] * 6
    threads = [threading.Thread(target=ask) for _ in range(6)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert len(seen) == 6 and max(seen) == 2


def test_nothing_private_is_logged(api, caplog):
    caplog.set_level(logging.DEBUG)
    logging.getLogger("probe").debug("the log is being captured")
    api.script = [message(GOOD | {"crop": "PRIVATE-REPLY"}), error(400, "invalid_request_error", "PRIVATE-ERROR"),
                  httpx2.ConnectError("PRIVATE-PROXY refused")]
    ask()
    for _ in range(2):
        with pytest.raises(client.ApiError) as e:
            ask()
        logging.getLogger("probe").error("step failed", exc_info=e.value)     # what the Supervisor does with it
    assert "the log is being captured" in caplog.text
    assert "answered 400" in caplog.text and "did not answer (APIConnectionError)" in caplog.text
    assert "PRIVATE" not in caplog.text and "test-key-not-real" not in caplog.text


# ---------------------------------------------------------------- the smoke test itself ----

LAND = {"document_type": "rtc_pahani", "script": "en", "holder_names": ["K. Example"], "village": "Exampleur",
        "survey_number": "41/2", "extent_text": "2-15-00", "extent_system": "acre_gunta", "crop_entries": [],
        "issue_date": "2020-02-11", "registration_number": None, "illegible": [], "is_marked_synthetic": True}


def test_smoke_calls_each_model_once_and_reads_an_image(api, capsys):
    api.script = [message({"total": 42}), message({"total": 42}), message(LAND)]
    assert smoke.main() == 0
    assert [b["model"] for b in api.bodies] == ["claude-haiku-5-5", "claude-sonnet-5-6", "claude-sonnet-5-6"]
    assert api.bodies[2]["messages"][0]["content"][0]["type"] == "image"
    assert capsys.readouterr().out.count("PASS") == 3


def test_smoke_reports_a_wrong_answer_and_a_refused_key(api, capsys):
    api.script = [message({"total": 41}), error(401, "authentication_error", "invalid x-api-key"),
                  message(LAND | {"survey_number": None})]
    assert smoke.main() == 1
    out = capsys.readouterr().out
    assert out.count("WRONG ANSWER") == 2 and "FAIL claude-sonnet-5-6 Sum: model API answered 401" in out
    assert "invalid x-api-key" in out
