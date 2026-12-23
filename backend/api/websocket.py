"""Authenticated real-time dashboard snapshots over WebSocket."""
from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend import config
from backend.api.system_routes import live_dashboard
from backend.db import get_conn
from backend.pairing import verify_token
from backend.security import host_allowed, loopback_trusted, origin_allowed

router = APIRouter()
logger = logging.getLogger("homeradar.websocket")


def dashboard_snapshot() -> dict:
    """One live snapshot, built by the same function as GET /dashboard.

    It used to assemble its own smaller payload, which left out the Approve/Block
    actions on quarantine alerts and the honest-score status fields: the dashboard
    replaces its alert list with each snapshot, so those actions vanished three
    seconds after the page loaded.
    """
    with get_conn() as conn:
        payload = live_dashboard(conn)
    return {"type": "snapshot", **payload}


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


# Browsers cannot send headers with a WebSocket, so the dashboard offers two
# protocols, this name and its token, and the server picks this one.
_PROTOCOL = "homeradar"


def _offered_protocols(websocket: WebSocket) -> list[str]:
    return [p.strip() for p in websocket.headers.get("sec-websocket-protocol", "").split(",") if p.strip()]


def _websocket_token(websocket: WebSocket) -> str | None:
    token = websocket.query_params.get("token")
    if not token:
        token = websocket.headers.get("x-homeradar-token")
    authorization = websocket.headers.get("authorization", "")
    if not token and authorization:
        scheme, separator, value = authorization.partition(" ")
        if separator and scheme.lower() == "bearer":
            token = value.strip()
    offered = _offered_protocols(websocket)
    if not token and len(offered) == 2 and offered[0] == _PROTOCOL:
        token = offered[1]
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
        await websocket.accept(subprotocol=_PROTOCOL if _PROTOCOL in _offered_protocols(websocket) else None)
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
