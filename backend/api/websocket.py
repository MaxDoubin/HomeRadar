"""Authenticated real-time dashboard snapshots over WebSocket."""
from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend import config, services
from backend.db import get_conn, models
from backend.monitor.blocklist_status import blocklist_status
from backend.monitor.trust_scoring import household_score
from backend.pairing import verify_token
from backend.security import host_allowed, loopback_trusted, origin_allowed

router = APIRouter()
logger = logging.getLogger("homeradar.websocket")


def dashboard_snapshot() -> dict:
    with get_conn() as conn:
        devices = models.list_devices(conn)
        open_alert_count = models.count_open_alerts(conn)
        alerts = models.list_alerts(conn, unresolved_only=True, limit=25)
        traffic = models.traffic_summary(conn, hours=24)
        score = household_score(conn)
        blocklist_state = blocklist_status(conn)["state"]
    return {
        "type": "snapshot",
        "status": {
            "device_count": len(devices),
            "open_alert_count": open_alert_count,
            "security_score": score["score"],
            # The dashboard merges snapshots over its /dashboard payload, so any
            # status field missing here would be wiped on the first tick.
            "dns_enabled": config.DNS_ENABLED,
            "blocklist_domains": services.blocklists.count,
            # never_downloaded / updating / ready / failed, so the sidebar line stays honest.
            "blocklist_status": blocklist_state,
        },
        "devices": devices,
        "alerts": alerts,
        "traffic": traffic,
    }


# --- Group F: shared snapshot hub -------------------------------------------
# One background task computes the snapshot (off the event loop, in a worker
# thread) every SNAPSHOT_INTERVAL_SECONDS while at least one client is
# connected, and broadcasts it to every client's single-slot queue. Cost is
# independent of the number of open dashboards.
SNAPSHOT_INTERVAL_SECONDS = 3.0
MAX_WEBSOCKET_CLIENTS = 50
_CLOSE_TRY_AGAIN_LATER = 1013

_clients: dict[WebSocket, asyncio.Queue] = {}
_snapshot_task: asyncio.Task | None = None
_hub_loop: asyncio.AbstractEventLoop | None = None
_compute_lock: asyncio.Lock | None = None
_latest: dict | None = None
_latest_at = 0.0


def _reset_if_new_loop() -> None:
    """Module state belongs to one event loop (matters for tests/reloads)."""
    global _snapshot_task, _hub_loop, _compute_lock, _latest
    loop = asyncio.get_running_loop()
    if _hub_loop is not loop:
        _clients.clear()
        _snapshot_task = None
        _latest = None
        _compute_lock = asyncio.Lock()
        _hub_loop = loop


def _publish(snapshot: dict) -> None:
    global _latest, _latest_at
    _latest, _latest_at = snapshot, time.monotonic()
    for queue in _clients.values():
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(snapshot)


async def _refresh() -> None:
    """Compute a fresh snapshot in a thread and broadcast it."""
    assert _compute_lock is not None
    async with _compute_lock:
        snapshot = await asyncio.to_thread(dashboard_snapshot)
    _publish(snapshot)


async def _snapshot_loop() -> None:
    while _clients:
        try:
            await _refresh()
        except Exception:
            logger.exception("Dashboard snapshot failed")
        await asyncio.sleep(SNAPSHOT_INTERVAL_SECONDS)


def _register(websocket: WebSocket) -> asyncio.Queue:
    global _snapshot_task
    queue: asyncio.Queue = asyncio.Queue(maxsize=1)
    _clients[websocket] = queue
    if _latest is not None and time.monotonic() - _latest_at < SNAPSHOT_INTERVAL_SECONDS:
        queue.put_nowait(_latest)  # late joiners don't wait for the next tick
    if _snapshot_task is None or _snapshot_task.done():
        _snapshot_task = asyncio.create_task(_snapshot_loop())
    return queue


def _unregister(websocket: WebSocket) -> None:
    global _latest
    _clients.pop(websocket, None)
    if not _clients:
        _latest = None  # nobody is refreshing it any more; don't serve it stale


async def shutdown_snapshot_hub() -> None:
    """Cancel the shared snapshot task (called from the app lifespan)."""
    global _snapshot_task, _latest
    task, _snapshot_task = _snapshot_task, None
    _clients.clear()
    _latest = None
    if task is not None and not task.done():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def _websocket_token(websocket: WebSocket) -> str | None:
    token = websocket.query_params.get("token")
    if not token:
        token = websocket.headers.get("x-homeradar-token")
    authorization = websocket.headers.get("authorization", "")
    if not token and authorization:
        scheme, separator, value = authorization.partition(" ")
        if separator and scheme.lower() == "bearer":
            token = value.strip()
    if not token:
        token = websocket.cookies.get("homeradar_token")
    return token or None


def _token_is_valid(token: str | None) -> bool:
    if not token:
        return False
    with get_conn() as conn:
        return verify_token(conn, token)


@router.websocket("/ws")
async def dashboard_websocket(websocket: WebSocket):
    # Public-demo visitors get the same access as the appliance's own screen;
    # see the demo-mode note in backend/security.py.
    if not host_allowed(websocket.headers.get("host")) or not origin_allowed(
        websocket.headers.get("origin"), websocket.headers.get("host")
    ):
        await websocket.close(code=4403, reason="Origin not allowed")
        return
    local = config.DEMO_MODE_ENABLED or loopback_trusted(
        websocket.headers, websocket.client.host if websocket.client else None
    )
    token = _websocket_token(websocket)
    token_valid = await asyncio.to_thread(_token_is_valid, token)

    # A supplied bad credential is always rejected, even from loopback. A
    # credential-free connection is allowed only for the appliance's own UI.
    if (token and not token_valid) or (not local and not token_valid):
        await websocket.close(code=4401, reason="Pairing token required")
        return

    _reset_if_new_loop()
    if len(_clients) >= MAX_WEBSOCKET_CLIENTS:
        await websocket.close(code=_CLOSE_TRY_AGAIN_LATER, reason="Too many dashboard connections")
        return

    # Register synchronously with the cap check (no await in between) so
    # concurrent connects cannot overshoot MAX_WEBSOCKET_CLIENTS.
    queue = _register(websocket)
    receiver: asyncio.Task | None = None
    getter: asyncio.Task | None = None
    try:
        await websocket.accept()
        while True:
            if receiver is None:
                receiver = asyncio.ensure_future(websocket.receive_text())
            if getter is None:
                getter = asyncio.ensure_future(queue.get())
            done, _ = await asyncio.wait({receiver, getter}, return_when=asyncio.FIRST_COMPLETED)
            if receiver in done:
                receiver.result()  # raises WebSocketDisconnect when the client leaves
                receiver = None
                # Any client message asks for a fresh snapshot (computations are serialized by the lock).
                try:
                    await _refresh()
                except Exception:
                    logger.exception("Dashboard snapshot failed")
            if getter in done:
                snapshot = getter.result()
                getter = None
                if token and not await asyncio.to_thread(_token_is_valid, token):
                    await websocket.close(code=4401, reason="Pairing token was revoked")
                    return
                await websocket.send_json(snapshot)
    except (WebSocketDisconnect, RuntimeError):
        return
    finally:
        for pending in (receiver, getter):
            if pending is not None and not pending.done():
                pending.cancel()
        _unregister(websocket)
