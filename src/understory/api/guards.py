"""Who may write, and how much a visitor may spend."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import threading
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Request
from sqlalchemy import Connection

from ..config import settings
from . import queries
from .problems import Problem
from .security import signed_in

_one_at_a_time = threading.Lock()


def client_address(request: Request) -> str:
    """The address the nearest proxy saw.

    A direct peer on a private or loopback address is our own proxy, and the address it appended is the last
    entry of X-Forwarded-For; everything left of it is whatever the sender typed. A public peer is the visitor,
    and its header is ignored. Behind two proxies that entry is the outer proxy, so visitors would share one
    allowance: such a host sets CLIENT_IP_HEADER to the header its outer proxy always overwrites.
    """
    peer = request.client.host if request.client else ""
    forwarded = [p.strip() for h in request.headers.getlist("x-forwarded-for") for p in h.split(",") if p.strip()]
    try:
        trusted = not ipaddress.ip_address(peer).is_global
    except ValueError:
        trusted = False
    named = request.headers.get(settings().client_ip_header) if settings().client_ip_header else None
    for candidate in (named, *forwarded[-1:]) if trusted else ():
        try:
            return str(ipaddress.ip_address(candidate or ""))
        except ValueError:
            pass
    return peer


def visitor_hash(request: Request) -> str:
    address = client_address(request)
    try:
        ip = ipaddress.ip_address(address)
        if ip.version == 6 and not ip.ipv4_mapped:           # one household or phone holds a whole /64
            address = str(ipaddress.ip_network((ip, 64), strict=False))
    except ValueError:
        pass
    # Salted with a server secret that is the same in every process and across restarts.
    s = settings()
    salt = s.database_url + (s.reviewer_token.get_secret_value() if s.reviewer_token else "")
    return hmac.new(salt.encode(), address.encode(), hashlib.sha256).hexdigest()


def room_for_files(c: Connection) -> None:
    """The database holds the pictures, and a free one is small: stop taking new ones before it is full."""
    if settings().demo_mode and queries.stored_mb(c) > settings().max_stored_mb:
        raise Problem(503, "STORAGE_FULL", "The demo has no room for more files today",
                      "visitors' files are deleted after a day; the recorded run stays open", {"Retry-After": "3600"})


def allow_live_run(c: Connection, visitor: str, plots: int) -> None:
    """Refuse a run that would pass a cap."""
    s = settings()
    room_for_files(c)
    mine, total = queries.live_run_plots(c, visitor)
    if mine + plots > s.live_run_per_ip_cap or total + plots > s.live_run_daily_cap:
        which = "your" if mine + plots > s.live_run_per_ip_cap else "the site's"
        raise Problem(429, "LIVE_RUN_LIMIT", "The limit for live runs is reached",
                      f"this run of {plots} plots would pass {which} limit for 24 hours; the recorded run stays open",
                      headers={"Retry-After": "3600"})


def spend_live_run(c: Connection, visitor: str, plots: int) -> None:
    """Count a run against the caps, or refuse it. The caller's transaction creates the cohort too."""
    queries.lock_live_runs(c)
    allow_live_run(c, visitor, plots)
    queries.add_live_run(c, visitor, plots)


@contextmanager
def heavy_work() -> Iterator[None]:
    """One file is parsed or decoded at a time, so memory holds one of them however many visitors send one."""
    if not _one_at_a_time.acquire(timeout=20):
        raise Problem(503, "BUSY", "The service is reading other files", "try again in a moment", {"Retry-After": "10"})
    try:
        yield
    finally:
        _one_at_a_time.release()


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
    if not signed_in(request.headers):
        raise Problem(401, "REVIEWER_TOKEN_REQUIRED", "A valid X-Reviewer-Token header is required")
