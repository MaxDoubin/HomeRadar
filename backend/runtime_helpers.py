"""Small, isolated helpers used by the packaged desktop entrypoint.

Kept separate from ``backend.main`` so the application logic stays untouched.
"""
from __future__ import annotations

import logging
import os
import threading
import time

logger = logging.getLogger("homeradar.runtime")

PARENT_PID_ENV = "HOMERADAR_PARENT_PID"


def parent_alive(pid: int) -> bool:
    """Return True if a process with this PID still exists."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        process_query_limited_information = 0x1000
        still_active = 259
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def start_parent_watchdog(interval: float = 2.0, exit_fn=os._exit) -> threading.Thread | None:
    """Exit this process when the Electron parent named by HOMERADAR_PARENT_PID dies.

    Does nothing when the variable is unset or invalid, so Docker/systemd
    deployments are unaffected.
    """
    raw = os.environ.get(PARENT_PID_ENV, "").strip()
    if not raw.isdigit() or int(raw) <= 0:
        return None
    pid = int(raw)

    def watch() -> None:
        while True:
            time.sleep(interval)
            if not parent_alive(pid):
                logger.warning("Parent process %s is gone; shutting down", pid)
                exit_fn(0)
                return

    thread = threading.Thread(target=watch, daemon=True, name="homeradar-parent-watchdog")
    thread.start()
    return thread


def warn_if_frontend_missing(frontend_dist) -> bool:
    """Log a warning (and return True) when the dashboard build is absent."""
    if frontend_dist.exists():
        return False
    logger.warning(
        "Dashboard files not found at %s; the web UI will return 404 (API still works).",
        frontend_dist,
    )
    return True
