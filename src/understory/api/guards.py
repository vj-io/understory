"""Who may write, and how much a visitor may spend."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress

from fastapi import Request
from sqlalchemy import Connection

from ..config import settings
from . import queries
from .problems import Problem


def client_address(request: Request) -> str:
    """The address the nearest proxy saw.

    A direct peer on a private or loopback address is our own proxy, and the address it appended is the last
    entry of X-Forwarded-For; everything left of it is whatever the sender typed. A public peer is the visitor,
    and its header is ignored. Behind two proxies visitors share the outer proxy's address, which limits more,
    never less.
    """
    peer = request.client.host if request.client else ""
    forwarded = [p.strip() for h in request.headers.getlist("x-forwarded-for") for p in h.split(",") if p.strip()]
    try:
        trusted = not ipaddress.ip_address(peer).is_global
    except ValueError:
        trusted = False
    if trusted and forwarded:
        try:
            return str(ipaddress.ip_address(forwarded[-1]))
        except ValueError:
            pass
    return peer


def visitor_hash(request: Request) -> str:
    # Salted with a server secret that is the same in every process and across restarts.
    s = settings()
    salt = s.database_url + (s.reviewer_token.get_secret_value() if s.reviewer_token else "")
    return hmac.new(salt.encode(), client_address(request).encode(), hashlib.sha256).hexdigest()


def spend_live_run(c: Connection, visitor: str, plots: int) -> None:
    """Count a run against the caps, or refuse it. The caller's transaction creates the cohort too."""
    s = settings()
    queries.lock_live_runs(c)
    mine, total = queries.live_run_plots(c, visitor)
    if mine + plots > s.live_run_per_ip_cap or total + plots > s.live_run_daily_cap:
        which = "your" if mine + plots > s.live_run_per_ip_cap else "the site's"
        raise Problem(429, "LIVE_RUN_LIMIT", "The limit for live runs is reached",
                      f"this run of {plots} plots would pass {which} limit for 24 hours; the recorded run stays open",
                      headers={"Retry-After": "3600"})
    queries.add_live_run(c, visitor, plots)


def read_only() -> Problem:
    return Problem(409, "COHORT_READ_ONLY", "This cohort is the recorded run and cannot be changed")


def require_writer(c: Connection, request: Request, cohort: dict) -> None:
    """Reviews and retries. The recording is read-only; demo and visitor cohorts are open in
    demo mode; everything else needs the reviewer token, and without a configured token nothing passes."""
    if cohort["recorded_at"]:
        raise read_only()
    s = settings()
    if s.demo_mode and (cohort["is_demo"] or queries.visitor_cohort(c, cohort["id"])):
        return
    expected = s.reviewer_token.get_secret_value() if s.reviewer_token else ""
    given = request.headers.get("x-reviewer-token", "")
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        raise Problem(401, "REVIEWER_TOKEN_REQUIRED", "A valid X-Reviewer-Token header is required")
