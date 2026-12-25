"""Work that repeats in the background: once an hour, every few minutes.

A feature lists ``JOBS = [Job("disk_guard", every=3600, run=look_at_the_disk)]``. ``run(conn)``
gets a database connection of its own and works in a thread of its own; the changes are saved
when it returns. A job never runs twice at the same time, and one that fails is noted and
tried again at its next turn.

``enabled`` is asked before each run. ``demo_only`` and ``real_home_only`` are there for work
that belongs to the simulated household of the public demo, or must never happen in it.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from backend import config
from backend.db import get_conn
from backend.dns.hooks import where

logger = logging.getLogger("homeradar.jobs")

# name -> {"last_run", "last_error"} of the jobs and of the loops in backend/main.py.
loop_status: dict[str, dict] = {}


def record(name: str, error: BaseException | None = None) -> None:
    status = loop_status.setdefault(name, {"last_run": None, "last_error": None})
    status["last_run"] = datetime.now(timezone.utc).isoformat()
    status["last_error"] = None if error is None else f"{type(error).__name__}: {error}"


def demo_only() -> bool:
    """Only in the public demo with its simulated household."""
    return config.simulated_home()


def real_home_only() -> bool:
    """Never in the public demo."""
    return not config.DEMO_MODE_ENABLED


@dataclass(frozen=True)
class Job:
    name: str
    every: float | Callable[[], float]  # seconds from one start to the next
    run: Callable[[Any], object]
    first_delay: float = 60
    enabled: Callable[[], bool] | None = None

    def seconds(self) -> float:
        return max(1.0, float(self.every() if callable(self.every) else self.every))


@dataclass
class _Turn:
    job: Job
    due: float
    running: threading.Thread | None = None


@dataclass
class _Clock:
    """The thread that starts each job when its time has come."""

    turns: dict[str, _Turn] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)
    wake: threading.Event = field(default_factory=threading.Event)
    stopped: bool = False

    def loop(self) -> None:
        while not self.stopped:
            self.wake.clear()
            with self.lock:
                wait = min((self._start_if_due(turn) for turn in self.turns.values()), default=60.0)
            self.wake.wait(min(60.0, max(0.05, wait)))

    def _start_if_due(self, turn: _Turn) -> float:
        """Start this job if its time has come; the seconds until it is worth looking again."""
        now = time.monotonic()
        if now < turn.due:
            return turn.due - now
        if turn.running is not None and turn.running.is_alive():
            return 1.0
        try:
            turn.due = now + turn.job.seconds()
        except Exception as error:
            turn.due = now + 60.0
            record(turn.job.name, error)
        turn.running = threading.Thread(
            target=_run, args=(turn.job,), daemon=True, name=f"homeradar-job-{turn.job.name}"
        )
        turn.running.start()
        return turn.due - now


def _run(job: Job) -> None:
    try:
        if job.enabled is not None and not job.enabled():
            return
        with get_conn() as conn:
            job.run(conn)
    except Exception as error:
        # Where and what, not the error's own words: they could repeat a website's name.
        logger.error("The background job %s failed: %s", job.name, where(error))
        record(job.name, error)
        loop_status[job.name]["last_error"] = where(error)
    else:
        record(job.name)


_clock: _Clock | None = None


def start(jobs: Iterable[Job]) -> None:
    """Start the clock for these jobs. Whatever was running before is stopped first."""
    global _clock
    stop()
    now = time.monotonic()
    clock = _Clock({job.name: _Turn(job, now + max(0.0, job.first_delay)) for job in jobs})
    if clock.turns:
        _clock = clock
        threading.Thread(target=clock.loop, daemon=True, name="homeradar-jobs").start()


def stop(timeout: float = 3.0) -> None:
    """No job starts any more; those that are at work get a moment to finish."""
    global _clock
    clock, _clock = _clock, None
    if clock is None:
        return
    clock.stopped = True
    clock.wake.set()
    deadline = time.monotonic() + timeout
    with clock.lock:
        working = [turn.running for turn in clock.turns.values() if turn.running is not None]
    for thread in working:
        thread.join(max(0.0, deadline - time.monotonic()))


def restart(name: str) -> bool:
    """Run this job now, also when its last run never came back. False: no such job.

    A run that hangs cannot be ended from outside, so it is given up; it must not matter if
    it finishes one day after all.
    """
    clock = _clock
    if clock is None:
        return False
    with clock.lock:
        turn = clock.turns.get(name)
        if turn is None:
            return False
        turn.running, turn.due = None, 0.0
    clock.wake.set()
    return True
