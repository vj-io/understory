"""Worker entry point.

Placeholder so `docker compose up` runs from day one. The Supervisor loop (claim a
job, run the step, commit state + events + next job in one transaction) replaces
the body of `main` in tasks T10 and T11; see docs/system-design.md section 1.
"""
from __future__ import annotations

import logging
import signal
import time

log = logging.getLogger("understory.worker")
_running = True


def _stop(*_: object) -> None:
    global _running
    _running = False


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log.info("worker started; no steps registered yet (tasks T10, T11)")
    while _running:
        time.sleep(1)
    log.info("worker stopped")


if __name__ == "__main__":
    main()
