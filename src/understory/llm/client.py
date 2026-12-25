"""One structured call to the model API. The only module that talks to it.

    submit(plot_id=..., agent="scout", model=..., system=..., content=..., schema=EvidencePlan) -> EvidencePlan

The model gets one tool, `submit`, and its input is the reply. The reply is validated against the schema and then by
`check`; one rejected reply is sent back once with the reasons. Prompts and replies are never logged or put into an
exception: they hold growers' data. What can be raised:

    ModelUnavailable    no answer: the Supervisor waits `retry_after` seconds, or backs off, and runs the step again
    Deferred            the breaker is open: the Supervisor waits without spending an attempt
    ModelRequestError   the API says the request itself is wrong: a bug here or a wrong setting
    ModelOutputError    two unusable replies in a row
    BudgetExhausted     this plot has no tokens left
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from functools import lru_cache
from typing import TypeVar

import anthropic
from anthropic.types import Message
from pydantic import BaseModel, ValidationError

from ..agents.desk import budget_left
from ..config import settings
from ..db import store
from ..workflow.context import ToolUnavailable
from ..workflow.supervisor import Deferred

log = logging.getLogger("understory.llm")
logging.getLogger("anthropic").setLevel(logging.INFO)      # at DEBUG the SDK logs whole request bodies

API_URL = "https://api.anthropic.com"
# OpenRouter drops `strict` from tools without this header, and may pick any host unless told otherwise.
OPENROUTER = {"extra_headers": {"x-anthropic-beta": "structured-outputs-2025-11-13"},
              "extra_body": {"provider": {"only": ["anthropic"], "data_collection": "deny"}}}
MAX_TOKENS = 8000               # thinking counts towards it and cannot be switched off on Sonnet 5.6
EFFORT = "medium"               # the API's default for both models, written down so that a new default changes nothing
BREAKER_FAILURES, BREAKER_OPEN_S = 5, 60
MAX_RETRY_AFTER_S = 3600        # no header may park a plot for longer

T = TypeVar("T", bound=BaseModel)


class ModelOutputError(RuntimeError):
    """The model answered twice and neither answer could be used."""


class BudgetExhausted(RuntimeError):
    """The plot has used its token budget."""


class ApiError(RuntimeError):
    """`detail` is the API's own message. It may quote the request, so nothing logs it; the smoke test prints it."""

    def __init__(self, reason: str, status: int | None = None, retry_after: float | None = None, detail: str = ""):
        super().__init__(reason)
        self.status, self.retry_after, self.detail = status, retry_after, detail


class ModelUnavailable(ApiError, ToolUnavailable):
    """No answer this time. To the Supervisor it is one more outside service that is down, not a failing step."""


class ModelRequestError(ApiError):
    """The request was refused as malformed. Sending it again will not help."""


# ---------------------------------------------------------------- breaker and slots ----

_lock = threading.Lock()
_failures = 0
_open_until = 0.0


def breaker_state() -> str:
    """`open` or `closed`, for this process."""
    return "open" if time.monotonic() < _open_until else "closed"


def _count(answered: bool) -> None:
    """Five failures in a row open the breaker. When it closes again the count still stands, so the next call is a
    probe: one more failure opens it at once, one answer clears it."""
    global _failures, _open_until
    with _lock:
        _failures = 0 if answered else _failures + 1
        _open_until = time.monotonic() + BREAKER_OPEN_S if _failures >= BREAKER_FAILURES else 0.0


@lru_cache
def _slots() -> threading.BoundedSemaphore:
    return threading.BoundedSemaphore(settings().llm_max_concurrency)


@lru_cache
def _client() -> anthropic.Anthropic:
    s = settings()
    # No retries here on purpose. The SDK sleeps for as long as a `retry-after` header says, which would hold a worker
    # and a slot; the job queue waits without holding either.
    return anthropic.Anthropic(api_key=s.anthropic_api_key.get_secret_value(), timeout=s.llm_timeout_s, max_retries=0,
                               base_url=s.anthropic_base_url or API_URL)


# ---------------------------------------------------------------- one call ----

@lru_cache
def _tool(schema: type[BaseModel]) -> dict:
    """`strict` makes the API hold the input to the schema. It cannot express a free-form object: the Scout's `args`
    would be sent as an object without keys and always come back empty, so that schema goes out as it is."""
    raw = schema.model_json_schema()
    free_form = any(p.get("additionalProperties") is True
                    for d in (raw, *raw.get("$defs", {}).values()) for p in d.get("properties", {}).values())
    tool = {"name": "submit", "description": "Hand in your finished answer. Call it exactly once."}
    if free_form:
        return tool | {"input_schema": raw}
    return tool | {"input_schema": anthropic.transform_schema(schema), "strict": True}


def _send(model: str, system: str, content: list[dict], schema: type[BaseModel]) -> Message:
    gateway = OPENROUTER if (settings().anthropic_base_url or "").startswith("https://openrouter.ai/") else {}
    try:
        reply = _client().messages.create(
            model=model, max_tokens=MAX_TOKENS, output_config={"effort": EFFORT},
            # Tools and system are the same for every plot an agent sees, so they are read from the cache.
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}], tools=[_tool(schema)],
            # Sonnet 5.6 answers 400 to a forced tool. The prompt asks for the call and `_read` insists on it.
            tool_choice={"type": "auto", "disable_parallel_tool_use": True},
            messages=[{"role": "user", "content": content}], **gateway)
    except anthropic.APIStatusError as exc:
        # `from None` everywhere: the Supervisor logs the chain, and the SDK's errors carry the response body.
        kind = ModelRequestError if exc.status_code in (400, 413, 422) else ModelUnavailable
        raise kind(f"model API answered {exc.status_code} ({exc.type}, request {exc.request_id})", exc.status_code,
                   _retry_after(exc.response.headers.get("retry-after")), exc.message) from None
    except anthropic.APIConnectionError as exc:                    # includes the SDK's timeout error
        raise ModelUnavailable(f"model API did not answer ({type(exc).__name__})", detail=str(exc)) from None
    if not isinstance(reply, Message):                             # a gateway's HTML page, for example
        raise ModelUnavailable("model API answered with something that is not a message")
    return reply


def _retry_after(header: str | None) -> float | None:
    try:
        return min(max(0.0, float(header)), MAX_RETRY_AFTER_S)
    except (TypeError, ValueError):
        return None


def _read(reply: Message, schema: type[T], check: Callable[[T], list[str]] | None) -> tuple[T | None, list[str]]:
    """The validated answer, or what is wrong with it. A tool call counts only when the reply finished normally."""
    if reply.stop_reason == "refusal":
        category = reply.stop_details.category if reply.stop_details else None
        return None, [f"the reply was refused by a safety check ({category or 'no category given'})"]
    if reply.stop_reason == "max_tokens":
        return None, ["the reply was cut off at the length limit: be much briefer"]
    call = next((b for b in reply.content if b.type == "tool_use" and b.name == "submit"), None)
    if reply.stop_reason != "tool_use" or call is None:
        return None, [f"the reply was not a finished call to `submit` (it stopped with {reply.stop_reason})"]
    try:
        obj = schema.model_validate(call.input)
    except ValidationError as exc:
        return None, [f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}"
                      for e in exc.errors(include_input=False, include_url=False, include_context=False)]
    return obj, check(obj) if check else []


def _record(plot_id: str | None, agent: str, model: str, reply: Message | None, ms: int, attempt: int,
            outcome: str) -> None:
    u = reply.usage if reply else None
    # Cached tokens count in full: the budget limits how much a plot may be read and written, not what it costs.
    cached = u.cache_read_input_tokens or 0 if u else 0
    tokens_in = u.input_tokens + (u.cache_creation_input_tokens or 0) + cached if u else 0
    tokens_out = u.output_tokens if u else 0
    log.info("%s %s: %s, %d tokens in (%d from cache), %d out, %d ms", agent, model, outcome, tokens_in, cached,
             tokens_out, ms)
    with store.tx() as c:
        store.log_llm_call(c, plot_id, agent, model, tokens_in, tokens_out, ms, attempt, outcome)


def submit(*, plot_id: str | None, agent: str, model: str, system: str, content: list[dict], schema: type[T],
           check: Callable[[T], list[str]] | None = None) -> T:
    """Ask once, and once more with the reasons if the answer is rejected. Every call writes one `llm_calls` row:
    `schema_repair` for a rejected first answer, `schema_fail` for a rejected second one."""
    obj, problems = None, []
    for attempt in (0, 1):
        if plot_id is not None and budget_left(plot_id) <= 0:
            raise BudgetExhausted("token budget exhausted")
        if attempt:                                 # the question again, not the rejected reply: a cut-off or refused
            note = "\n- ".join(["Your previous answer to this was rejected:", *problems])     # turn cannot be replayed
            content = [*content, {"type": "text", "text": note + "\nCall `submit` again with these points corrected."}]
        with _slots():
            if breaker_state() == "open":
                raise Deferred("the model API is not answering, calls are paused",
                               max(1.0, _open_until - time.monotonic()))
            reply, outcome, t0 = None, "error", time.monotonic()
            try:
                reply = _send(model, system, content, schema)
                _count(answered=True)
                obj, problems = _read(reply, schema, check)
                outcome = "ok" if not problems else "schema_fail" if attempt else "schema_repair"
            except ModelUnavailable as exc:
                _count(answered=False)
                outcome = "rate_limited" if exc.status == 429 else "error"
                raise
            finally:
                _record(plot_id, agent, model, reply, int((time.monotonic() - t0) * 1000), attempt, outcome)
        if not problems:
            return obj
    # What our own checks found can quote the reply, so the event log gets the count and the caller gets the list.
    why = "; ".join(problems)[:300] if obj is None else f"{len(problems)} rule(s) of the desk broken"
    exc = ModelOutputError(f"{agent}: no usable answer after one repair: {why}")
    exc.problems = problems
    raise exc
