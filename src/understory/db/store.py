"""Every SQL statement in the service. Callers own the transaction: each function takes an open connection.

    with store.tx() as c:
        store.append_event(c, plot_id, "AGENT_STEP", "scout", {...})
"""
from __future__ import annotations

import hashlib
import json
import math
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, text

from ..config import settings
from ..domain.models import EvidenceItem, FactModel

GENESIS = "0" * 64
JSON_COLUMNS = {"geometry", "decision", "narrative", "challenge", "submission", "open_requests"}


@lru_cache
def engine() -> Engine:
    s = settings()
    # Each worker thread holds one connection at a time; the rest serve web requests.
    return create_engine(s.database_url, pool_pre_ping=True, pool_size=s.worker_concurrency + 6, max_overflow=10,
                         connect_args={"connect_timeout": 5}, hide_parameters=True)   # rows hold growers' data


@contextmanager
def tx() -> Iterator[Connection]:
    with engine().begin() as c:
        yield c


def _rows(c: Connection, sql: str, /, **p) -> list[dict]:
    return [dict(r) for r in c.execute(text(sql), p).mappings()]


def _row(c: Connection, sql: str, /, **p) -> dict | None:
    r = c.execute(text(sql), p).mappings().first()
    return dict(r) if r else None


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


# ---------------------------------------------------------------- canonical json ----

def clean(s: str) -> str:
    """Text the database can store: no NUL, and no half of a surrogate pair."""
    return s.replace("\x00", "").encode("utf-8", "replace").decode()


def plain(x: Any) -> Any:
    """Reduce to JSON values that survive a round trip through jsonb unchanged, so hashes can be recomputed."""
    if isinstance(x, dict):
        return {clean(str(k)): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set, frozenset)):
        return [plain(v) for v in (sorted(x) if isinstance(x, (set, frozenset)) else x)]
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, str):
        return clean(x)
    if hasattr(x, "item"):                    # numpy scalar
        return plain(x.item())
    if isinstance(x, float):
        if not math.isfinite(x):
            return None
        if abs(x) >= 1e16:
            return int(x)
        return x if x else 0.0                # jsonb drops the sign of -0.0
    if isinstance(x, (datetime, date)):
        return x.isoformat()
    if isinstance(x, int):
        return int(x)
    return str(x)


def canonical(x: Any) -> str:
    return json.dumps(plain(x), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256(s: str | bytes) -> str:
    return hashlib.sha256(s.encode() if isinstance(s, str) else s).hexdigest()


# ---------------------------------------------------------------- events ----

def event_body(e: dict) -> str:
    """The exact text that is hashed after `prev_hash`. Served to clients so anyone can re-check the chain."""
    created = e["created_at"].astimezone(UTC).isoformat(timespec="microseconds")
    return canonical({k: e[k] for k in ("plot_id", "seq", "type", "actor", "from_state", "to_state", "payload")}
                     | {"created_at": created})


def append_event(c: Connection, plot_id: str, type_: str, actor: str, payload: dict | None = None,
                 from_state: str | None = None, to_state: str | None = None) -> dict:
    c.execute(text("SELECT 1 FROM plots WHERE id = :p FOR UPDATE"), {"p": plot_id})  # serialises seq per plot
    last = _row(c, "SELECT seq, hash FROM events WHERE plot_id = :p ORDER BY seq DESC LIMIT 1", p=plot_id)
    e = {"plot_id": plot_id, "seq": (last["seq"] + 1) if last else 1, "type": type_, "actor": actor,
         "from_state": from_state, "to_state": to_state, "payload": plain(payload or {}),
         "prev_hash": last["hash"] if last else GENESIS, "created_at": datetime.now(UTC)}
    e["hash"] = sha256(e["prev_hash"] + event_body(e))
    c.execute(text("""INSERT INTO events (plot_id, seq, type, actor, from_state, to_state, payload, prev_hash, hash,
                      created_at) VALUES (:plot_id, :seq, :type, :actor, :from_state, :to_state,
                      CAST(:pl AS jsonb), :prev_hash, :hash, :created_at)"""),
              {k: v for k, v in e.items() if k != "payload"} | {"pl": canonical(e["payload"])})
    return e


def plot_events(c: Connection, plot_id: str) -> list[dict]:
    return _rows(c, "SELECT * FROM events WHERE plot_id = :p ORDER BY seq", p=plot_id)


def verify_chain(events: list[dict]) -> bool:
    """True when the sequence is unbroken and every hash re-computes. An empty log is not verified."""
    prev = GENESIS
    for n, e in enumerate(events, 1):
        if e["seq"] != n or e["prev_hash"] != prev or e["hash"] != sha256(prev + event_body(e)):
            return False
        prev = e["hash"]
    return bool(events)


def cohort_events(c: Connection, cohort_id: str, after: tuple[datetime, str, int] | None = None,
                  limit: int = 500) -> list[dict]:
    """Events of a whole cohort in time order; `after` is the (created_at, plot_id, seq) of the last one seen."""
    cond = "AND (e.created_at, e.plot_id, e.seq) > (:t, :p, :s)" if after else ""
    params = dict(zip("tps", after, strict=True)) if after else {}
    return _rows(c, f"""SELECT e.* FROM events e JOIN plots p ON p.id = e.plot_id WHERE p.cohort_id = :c {cond}
                        ORDER BY e.created_at, e.plot_id, e.seq LIMIT :n""", c=cohort_id, n=limit, **params)


# ---------------------------------------------------------------- cohorts and plots ----

def create_cohort(c: Connection, name: str, region: str, commodity: str, policy_version: int,
                  profile: str = "eu_map", is_demo: bool = False) -> str:
    cid = new_id("coh")
    c.execute(text("""INSERT INTO cohorts (id, name, region, commodity, policy_version, screening_profile, is_demo)
                      VALUES (:i, :n, :r, :m, :v, :s, :d)"""),
              {"i": cid, "n": name, "r": region, "m": commodity, "v": policy_version, "s": profile, "d": is_demo})
    return cid


def cohort(c: Connection, cohort_id: str) -> dict | None:
    return _row(c, "SELECT * FROM cohorts WHERE id = :c", c=cohort_id)


def cohorts(c: Connection) -> list[dict]:
    return _rows(c, "SELECT * FROM cohorts ORDER BY is_demo DESC, created_at DESC")


def cohort_counts(c: Connection, cohort_id: str) -> dict:
    rows = _rows(c, "SELECT state, verdict, ever_flagged FROM plots WHERE cohort_id = :c", c=cohort_id)
    by_state, by_verdict = {}, {}
    for r in rows:
        by_state[r["state"]] = by_state.get(r["state"], 0) + 1
        if r["verdict"]:
            by_verdict[r["verdict"]] = by_verdict.get(r["verdict"], 0) + 1
    return {"plots": len(rows), "by_state": by_state, "by_verdict": by_verdict,
            "flagged": sum(r["ever_flagged"] for r in rows)}


def create_plot(c: Connection, cohort_id: str, submission: dict, country: str, commodity: str,
                producer_name: str = "(unread)") -> str:
    """A plot in RECEIVED with its raw submission; intake fills the rest."""
    pid = new_id("plt")
    c.execute(text("""INSERT INTO plots (id, cohort_id, producer_name, country, commodity, state, submission)
                      VALUES (:i, :c, :n, :k, :m, 'RECEIVED', CAST(:s AS jsonb))"""),
              {"i": pid, "c": cohort_id, "n": producer_name, "k": country, "m": commodity, "s": canonical(submission)})
    append_event(c, pid, "STATE_CHANGED", "supervisor", {"note": "submission received"}, None, "RECEIVED")
    enqueue(c, pid, "intake")
    return pid


def plot(c: Connection, plot_id: str, lock: bool = False) -> dict | None:
    return _row(c, "SELECT * FROM plots WHERE id = :p" + (" FOR UPDATE" if lock else ""), p=plot_id)


def cohort_plots(c: Connection, cohort_id: str) -> list[dict]:
    return _rows(c, "SELECT * FROM plots WHERE cohort_id = :c ORDER BY id", c=cohort_id)


PLOT_FIELDS = {"producer_name", "producer_ref", "village", "subdistrict", "district", "declared_area_ha", "geometry",
               "source_decimals", "language", "state", "flags", "ever_flagged", "verdict", "decision", "narrative",
               "challenge", "revision", "evidence_rounds", "open_requests", "submission"}


def update_plot(c: Connection, plot_id: str, fields: dict) -> None:
    if not fields:
        return
    if unknown := set(fields) - PLOT_FIELDS:   # column names are interpolated below: only known ones pass
        raise ValueError(f"not a plot field: {sorted(unknown)}")
    sets = ", ".join(f"{k} = CAST(:{k} AS jsonb)" if k in JSON_COLUMNS else f"{k} = :{k}" for k in fields)
    values = {k: (None if v is None else canonical(v)) if k in JSON_COLUMNS else v for k, v in fields.items()}
    c.execute(text(f"UPDATE plots SET {sets}, updated_at = now() WHERE id = :_id"), values | {"_id": plot_id})


def add_revision(c: Connection, plot_id: str, revision: int, geometry: dict | None, area: float | None,
                 origin: str) -> None:
    c.execute(text("""INSERT INTO plot_revisions (plot_id, revision, geometry, declared_area_ha, origin)
                      VALUES (:p, :r, CAST(:g AS jsonb), :a, :o)"""),
              {"p": plot_id, "r": revision, "g": canonical(geometry) if geometry else None, "a": area, "o": origin})


def revisions(c: Connection, plot_id: str) -> list[dict]:
    return _rows(c, "SELECT * FROM plot_revisions WHERE plot_id = :p ORDER BY revision", p=plot_id)


# ---------------------------------------------------------------- evidence ----

def put_blob(c: Connection, data: bytes, media_type: str) -> str:
    bid = sha256(data)
    c.execute(text("""INSERT INTO blobs (id, media_type, bytes) VALUES (:i, :m, :b)
                      ON CONFLICT (id) DO UPDATE SET created_at = now()"""),   # still wanted: see purge_visitors
              {"i": bid, "m": media_type, "b": data})
    return bid


def blob(c: Connection, blob_id: str) -> dict | None:
    return _row(c, "SELECT * FROM blobs WHERE id = :b", b=blob_id)


def geometry_key(p: dict) -> str:
    """Names the boundary and area an evidence item was gathered for."""
    return sha256(canonical([p["geometry"], p["declared_area_ha"]]))


def screened_as_it_stands(c: Connection, p: dict) -> bool:
    return any(e["kind"] == "screening" and e["payload"].get("geometry_key") == geometry_key(p)
               for e in evidence(c, p["id"]))


def find_evidence(c: Connection, plot_id: str, tool: str, inputs_sha256: str) -> dict | None:
    return _row(c, "SELECT * FROM evidence WHERE plot_id = :p AND tool = :t AND inputs_sha256 = :h",
                p=plot_id, t=tool, h=inputs_sha256)


def put_evidence(c: Connection, item: EvidenceItem) -> str:
    """Store one evidence item and its facts. Storing the same inputs twice returns the first item's id."""
    done = _row(c, """INSERT INTO evidence (id, plot_id, kind, tool, inputs_sha256, payload, blob_ids, created_at)
                      VALUES (:i, :p, :k, :t, :h, CAST(:pl AS jsonb), :b, :at)
                      ON CONFLICT (plot_id, tool, inputs_sha256) DO NOTHING RETURNING id""",
                i=item.id, p=item.plot_id, k=item.kind, t=item.tool, h=item.inputs_sha256,
                pl=canonical(item.payload), b=item.blob_ids, at=item.created_at)
    if not done:
        return find_evidence(c, item.plot_id, item.tool, item.inputs_sha256)["id"]
    put_facts(c, item.plot_id, item.facts)
    return item.id


def put_facts(c: Connection, plot_id: str, facts: list[FactModel]) -> None:
    for f in facts:
        c.execute(text("""INSERT INTO facts (plot_id, id, value, unit, decimals, evidence_id)
                          VALUES (:p, :i, CAST(:v AS jsonb), :u, :d, :e) ON CONFLICT (plot_id, id) DO UPDATE SET
                          value = excluded.value, unit = excluded.unit, decimals = excluded.decimals,
                          evidence_id = excluded.evidence_id"""),
                  {"p": plot_id, "i": f.id, "v": canonical(f.value), "u": f.unit, "d": f.decimals, "e": f.source})


def evidence(c: Connection, plot_id: str) -> list[dict]:
    return _rows(c, "SELECT * FROM evidence WHERE plot_id = :p ORDER BY created_at, id", p=plot_id)


def facts(c: Connection, plot_id: str) -> list[dict]:
    return _rows(c, "SELECT * FROM facts WHERE plot_id = :p ORDER BY id", p=plot_id)


# ---------------------------------------------------------------- queue ----

def enqueue(c: Connection, plot_id: str, step: str, delay_s: float = 0, priority: int = 100,
            max_attempts: int = 4) -> None:
    """Idempotent: a live job for the same plot and step already covers the request."""
    c.execute(text("""INSERT INTO jobs (plot_id, step, priority, max_attempts, run_after)
                      VALUES (:p, :s, :r, :m, now() + make_interval(secs => :d))
                      ON CONFLICT (plot_id, step) WHERE status IN ('queued', 'running') DO NOTHING"""),
              {"p": plot_id, "s": step, "r": priority, "m": max_attempts, "d": delay_s})


def claim(c: Connection, worker: str) -> dict | None:
    return _row(c, """UPDATE jobs SET status = 'running', locked_by = :w, locked_at = now(), attempts = attempts + 1
                      WHERE id = (SELECT id FROM jobs WHERE status = 'queued' AND run_after <= now()
                                  ORDER BY priority, id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""", w=worker)


def still_owned(c: Connection, job: dict) -> bool:
    """Lock the job row and confirm this attempt still holds it (the sweeper may have handed it on)."""
    r = _row(c, "SELECT status, locked_by, attempts FROM jobs WHERE id = :i FOR UPDATE", i=job["id"])
    return bool(r) and (r["status"], r["locked_by"], r["attempts"]) == ("running", job["locked_by"], job["attempts"])


def touch(c: Connection, job: dict) -> None:
    """Heartbeat, so a long but live step is not swept."""
    c.execute(text("UPDATE jobs SET locked_at = now() WHERE id = :i AND locked_by = :w AND status = 'running'"),
              {"i": job["id"], "w": job["locked_by"]})


def finish(c: Connection, job_id: int) -> None:
    c.execute(text("UPDATE jobs SET status = 'done' WHERE id = :i"), {"i": job_id})


def cancel(c: Connection, plot_id: str, step: str) -> None:
    c.execute(text("UPDATE jobs SET status = 'done', last_error = 'cancelled' "
                   "WHERE plot_id = :p AND step = :s AND status = 'queued'"), {"p": plot_id, "s": step})


def reschedule(c: Connection, job_id: int, delay_s: float, error: str, refund_attempt: bool = False,
               waited: bool = False) -> None:
    c.execute(text("""UPDATE jobs SET status = 'queued', run_after = now() + make_interval(secs => :d),
                      last_error = :e, locked_by = NULL, attempts = attempts - :r, waits = waits + :w
                      WHERE id = :i"""),
              {"i": job_id, "d": delay_s, "e": error[:2000], "r": int(refund_attempt), "w": int(waited)})


def bury(c: Connection, job_id: int, error: str) -> None:
    c.execute(text("UPDATE jobs SET status = 'dead', last_error = :e WHERE id = :i"),
              {"i": job_id, "e": error[:2000]})


def clear_facts(c: Connection, plot_id: str) -> None:
    """The boundary or the area changed: what was measured on the old one no longer describes this plot."""
    c.execute(text("DELETE FROM facts WHERE plot_id = :p"), {"p": plot_id})


def documents(c: Connection, plot_id: str) -> list[str]:
    """Blob ids sent with the submission or by the grower, oldest first, each once."""
    p = plot(c, plot_id)
    sent = [b for m in messages(c, plot_id) if m["direction"] == "in" for b in m["blob_ids"]]
    return list(dict.fromkeys([*p["submission"].get("documents", []), *sent]))


def blob_used_elsewhere(c: Connection, plot_id: str, cohort_id: str, blob_id: str) -> bool:
    """True when another plot of the cohort relies on the same file."""
    return bool(_row(c, """SELECT 1 FROM plots p LEFT JOIN messages m ON m.plot_id = p.id AND m.direction = 'in'
                           WHERE p.cohort_id = :c AND p.id <> :p
                           AND (p.submission->'documents' @> to_jsonb(CAST(:b AS text)) OR :b = ANY(m.blob_ids))
                           LIMIT 1""", c=cohort_id, p=plot_id, b=blob_id))


def sweep(c: Connection, visibility_timeout_s: int) -> int:
    """Return jobs whose worker went silent to the queue."""
    return c.execute(text("""UPDATE jobs SET status = 'queued', locked_by = NULL, last_error = 'worker went silent'
                             WHERE status = 'running' AND locked_at < now() - make_interval(secs => :s)"""),
                     {"s": visibility_timeout_s}).rowcount


def purge_visitors(c: Connection, keep_h: float) -> int:
    """Delete what visitors sent more than `keep_h` hours ago: their cohorts, and files nothing else refers to."""
    old = [r["id"] for r in _rows(c, """
        SELECT id FROM cohorts k WHERE NOT is_demo AND recorded_at IS NULL
        AND created_at < now() - make_interval(secs => :s)
        AND EXISTS (SELECT 1 FROM plots p WHERE p.cohort_id = k.id AND p.submission->>'via' = 'visitor')""",
        s=keep_h * 3600)]
    if old:
        c.execute(text("DELETE FROM cohorts WHERE id = ANY(:i)"), {"i": old})
    c.execute(text("""
        DELETE FROM blobs b WHERE created_at < now() - make_interval(secs => :s)
        AND NOT EXISTS (SELECT 1 FROM evidence e WHERE b.id = ANY(e.blob_ids))
        AND NOT EXISTS (SELECT 1 FROM messages m WHERE b.id = ANY(m.blob_ids))
        AND NOT EXISTS (SELECT 1 FROM plots p WHERE p.submission->'documents' ? b.id)"""), {"s": keep_h * 3600})
    return len(old)


def queue_stats(c: Connection) -> dict:
    return _row(c, """SELECT count(*) FILTER (WHERE status = 'queued' AND run_after <= now()) AS queue_depth,
                      count(*) FILTER (WHERE status = 'running') AS running,
                      count(*) FILTER (WHERE status = 'dead') AS dead,
                      coalesce(extract(epoch FROM now() - min(run_after)
                               FILTER (WHERE status = 'queued' AND run_after <= now())), 0)::float AS oldest_job_age_s
                      FROM jobs""")


# ---------------------------------------------------------------- messages, reviews, precedents ----

def add_message(c: Connection, plot_id: str, direction: str, language: str, body: str, gloss: str | None = None,
                blob_ids: list[str] | None = None) -> int:
    return _row(c, """INSERT INTO messages (plot_id, direction, language, body, english_gloss, blob_ids)
                      VALUES (:p, :d, :l, :b, :g, :x) RETURNING id""",
                p=plot_id, d=direction, l=language, b=clean(body), g=gloss, x=blob_ids or [])["id"]


def messages(c: Connection, plot_id: str) -> list[dict]:
    return _rows(c, "SELECT * FROM messages WHERE plot_id = :p ORDER BY id", p=plot_id)


def unread_messages(c: Connection, plot_id: str) -> bool:
    return bool(_row(c, "SELECT 1 FROM messages WHERE plot_id = :p AND direction = 'in' AND NOT processed LIMIT 1",
                     p=plot_id))


def mark_processed(c: Connection, message_ids: list[int], glosses: dict[int, str]) -> None:
    c.execute(text("UPDATE messages SET processed = true WHERE id = ANY(:i)"), {"i": message_ids})
    for i, gloss in glosses.items():
        c.execute(text("UPDATE messages SET english_gloss = :g WHERE id = :i"), {"g": gloss, "i": i})


def add_review(c: Connection, plot_id: str, reviewer: str, decision: str, justification: str, verdict: str) -> None:
    c.execute(text("""INSERT INTO reviews (plot_id, reviewer, decision, justification, verdict_at_review)
                      VALUES (:p, :r, :d, :j, :v)"""),
              {"p": plot_id, "r": reviewer, "d": decision, "j": justification, "v": verdict})


def reviews(c: Connection, plot_id: str) -> list[dict]:
    return _rows(c, "SELECT * FROM reviews WHERE plot_id = :p ORDER BY id", p=plot_id)


def add_precedent(c: Connection, region: str, features: dict, verdict: str, decision: str, justification: str,
                  only_cohort: str | None = None) -> None:
    c.execute(text("""INSERT INTO precedents (region, features, verdict, decision, justification, cohort_id)
                      VALUES (:r, CAST(:f AS jsonb), :v, :d, :j, :c)"""),
              {"r": region, "f": canonical(features), "v": verdict, "d": decision, "j": justification,
               "c": only_cohort})


def precedents(c: Connection, region: str, cohort_id: str) -> list[dict]:
    return _rows(c, """SELECT * FROM precedents WHERE region = :r AND (cohort_id IS NULL OR cohort_id = :c)
                       ORDER BY id DESC LIMIT 200""", r=region, c=cohort_id)


# ---------------------------------------------------------------- telemetry ----

def log_llm_call(c: Connection, plot_id: str | None, agent: str, model: str, input_tokens: int, output_tokens: int,
                 latency_ms: int, retries: int, outcome: str) -> None:
    c.execute(text("""INSERT INTO llm_calls (plot_id, agent, model, input_tokens, output_tokens, latency_ms, retries,
                      outcome) VALUES (:p, :a, :m, :i, :o, :l, :r, :u)"""),
              {"p": plot_id, "a": agent, "m": model, "i": input_tokens, "o": output_tokens, "l": latency_ms,
               "r": retries, "u": outcome})


def tokens_used(c: Connection, plot_id: str) -> int:
    return _row(c, "SELECT coalesce(sum(input_tokens + output_tokens), 0)::int AS n FROM llm_calls WHERE plot_id = :p",
                p=plot_id)["n"]


def log_tool_call(c: Connection, plot_id: str | None, tool: str, latency_ms: int, cache_hit: bool, outcome: str,
                  source: str | None = None) -> None:
    c.execute(text("""INSERT INTO tool_calls (plot_id, tool, latency_ms, cache_hit, outcome, source)
                      VALUES (:p, :t, :l, :h, :o, :s)"""),
              {"p": plot_id, "t": tool, "l": latency_ms, "h": cache_hit, "o": outcome, "s": source})
