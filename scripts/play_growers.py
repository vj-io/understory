#!/usr/bin/env python
"""Act as the growers of a demo cohort, through the public API only.

    python scripts/play_growers.py --api http://localhost:8080 --cohort <id> --replies data/demo/replies.json

A grower sends their next scripted reply when a plot is in AWAITING_FARMER and has been asked. Progress is read
from the plot's own events, so the script can be stopped and started again without sending anything twice.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import time
from pathlib import Path

import httpx

SETTLED = {"AWAITING_FARMER", "IN_REVIEW", "FAILED", "APPROVED", "REJECTED", "PACKAGED"}


def due(events: list[dict]) -> int | None:
    """Which reply (counting from 0) the grower should send now; None while the desk still has the turn."""
    waiting_since = asked = last_in = read = 0
    sent = 0
    for e in events:
        p = e.get("payload") or {}
        if e["type"] == "STATE_CHANGED" and e.get("to_state") == "AWAITING_FARMER":
            waiting_since = e["seq"]
        elif e["type"] == "MESSAGE" and p.get("direction") == "out":
            asked = e["seq"]
        elif e["type"] == "MESSAGE" and p.get("direction") == "in":
            last_in, sent = e["seq"], sent + 1
        elif e["type"] == "AGENT_STEP" and p.get("step") == "reply" and p.get("status") == "finished":
            read = e["seq"]
    # Asked during this wait, and anything sent earlier has either been read or belongs to an earlier wait.
    return sent if asked > waiting_since and (last_in < waiting_since or read > last_in) else None


def in_words(reply: dict, messages: list[dict]) -> str:
    """The text in the language the grower was last asked in, if the script has it."""
    asked_in = next((m["language"] for m in reversed(messages) if m["direction"] == "out"), "en")
    return reply.get(f"body_{asked_in}", reply["body"])


def send(client: httpx.Client, plot_id: str, reply: dict, body: str, base: Path) -> int:
    files = [("attachments", (Path(a).name, (base / a).read_bytes(), mimetypes.guess_type(a)[0]))
             for a in reply.get("attachments", [])]
    # A text part, not a form field: without attachments httpx would otherwise send urlencoded, not multipart.
    r = client.post(f"/api/plots/{plot_id}/messages", files=[("body", (None, body)), *files])
    if r.status_code != 409:                                  # 409: the plot moved on between the look and the send
        r.raise_for_status()
    return r.status_code


def play(client: httpx.Client, cohort_id: str, replies: dict, base: Path, *, poll_s: float = 3,
         timeout_s: float = 1800, log=print) -> int:
    """Send replies until nothing in the cohort is still being worked on and nobody has more to say."""
    deadline, sent = time.monotonic() + timeout_s, 0
    while True:
        r = client.get(f"/api/cohorts/{cohort_id}/plots")
        r.raise_for_status()
        busy = 0
        for feature in r.json()["features"]:
            card = feature["properties"]
            if card["state"] != "AWAITING_FARMER":
                busy += card["state"] not in SETTLED
                continue
            d = client.get(f"/api/plots/{card['id']}")
            d.raise_for_status()
            detail = d.json()
            script = replies.get(detail.get("producer_ref"), [])
            turn = due(detail["events"])
            if turn is None:                                  # not asked yet, or the last reply is unread
                busy += 1
            elif turn < len(script):
                status = send(client, card["id"], script[turn], in_words(script[turn], detail["messages"]), base)
                log(f"{detail['producer_ref']}: reply {turn + 1} of {len(script)} ({status})")
                sent += status != 409
                busy += 1
        if not busy:
            log(f"done: {sent} replies sent; remaining waits are growers who do not answer")
            return sent
        if time.monotonic() > deadline:
            log(f"stopped after {timeout_s:.0f} s with {busy} plots still moving; {sent} replies sent")
            return sent
        time.sleep(poll_s)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--api", default="http://localhost:8080")
    ap.add_argument("--cohort", required=True)
    ap.add_argument("--replies", type=Path, required=True)
    ap.add_argument("--timeout", type=float, default=1800)
    args = ap.parse_args(argv)
    replies = json.loads(args.replies.read_text(encoding="utf-8"))
    with httpx.Client(base_url=args.api, timeout=30) as client:
        play(client, args.cohort, replies, args.replies.parent, timeout_s=args.timeout)


if __name__ == "__main__":
    main()
