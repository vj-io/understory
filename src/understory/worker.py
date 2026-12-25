"""Worker entry point: `python -m understory.worker`. Threads claim jobs until SIGTERM."""
from __future__ import annotations

import logging
import signal
import threading

from .workflow.supervisor import Pool

log = logging.getLogger("understory.worker")
STOP_WITHIN_S = 25          # inside the 30 s a container runtime allows; an unfinished job is swept and retried


def start_pool() -> Pool:
    from .tools import TOOLS  # written at integration: every tool of every component
    return Pool(TOOLS if isinstance(TOOLS, dict) else {t.name: t for t in TOOLS}).start()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    pool = start_pool()
    log.info("worker %s started with %s threads", pool.name, pool.size)
    stop.wait()
    pool.join(STOP_WITHIN_S)
    log.info("worker stopped")


if __name__ == "__main__":
    main()
