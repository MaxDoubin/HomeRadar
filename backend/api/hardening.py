"""Group F request hardening: body size limit, error envelope, API version header.

Registered with a single ``install_hardening(app)`` call. Error bodies keep the
legacy ``detail`` key and gain ``error: {code, message}`` so existing clients
keep working.
"""
from __future__ import annotations

import json
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend import config
from backend.dns.hooks import without_words

logger = logging.getLogger("homeradar.hardening")

API_VERSION = "1"
VERSION_HEADER = "X-HomeRadar-API-Version"

_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    502: "bad_gateway",
    503: "service_unavailable",
}


def error_code(status: int) -> str:
    return _CODES.get(status, f"http_{status}")


def _message_from_detail(detail, status: int) -> str:
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list) and detail and isinstance(detail[0], dict):
        first = detail[0]
        loc = ".".join(str(part) for part in first.get("loc", ()) if part != "body")
        text = str(first.get("msg", "Invalid request"))
        return f"{loc}: {text}" if loc else text
    return error_code(status).replace("_", " ").capitalize()


def error_body(status: int, detail, message: str | None = None) -> dict:
    return {
        "detail": detail,
        "error": {"code": error_code(status), "message": message or _message_from_detail(detail, status)},
    }


def _is_body_exempt(method: str, path: str) -> bool:
    """Backup upload/restore routes legitimately carry whole databases."""
    return method in {"POST", "PUT"} and path.startswith("/backups/")


class _TooLarge(Exception):
    pass


class HardeningMiddleware:
    """Pure-ASGI: 413 for oversized bodies, version header, error-envelope backfill."""

    def __init__(self, app, max_body_bytes: int | None = None):
        self.app = app
        self._max = max_body_bytes

    @property
    def max_body_bytes(self) -> int:
        return self._max if self._max is not None else config.MAX_REQUEST_BODY_BYTES

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        path = scope.get("path", "")
        limit = config.BACKUP_UPLOAD_MAX_BYTES if _is_body_exempt(method, path) else self.max_body_bytes

        state: dict = {"started": False, "buffer": None, "start": None, "too_large": False, "replaced": False}

        async def respond_413():
            body = json.dumps(
                error_body(413, "Request body too large.", f"Request body exceeds {limit} bytes.")
            ).encode()
            await send_wrapped(
                {
                    "type": "http.response.start",
                    "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"connection", b"close")],
                    "_413": True,
                }
            )
            await send_wrapped({"type": "http.response.body", "body": body, "_413": True})

        declared = None
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = None
                break

        async def send_wrapped(message):
            if state["replaced"] and not message.get("_413"):
                return
            if state["too_large"] and not message.get("_413"):
                # The app swallowed our receive error (e.g. FastAPI turns it into
                # a 400); replace whatever it answers with the 413.
                if state["started"]:
                    return
                state["started"] = True
                state["replaced"] = True
                await respond_413()
                return
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != VERSION_HEADER.lower().encode()]
                headers.append((VERSION_HEADER.lower().encode(), API_VERSION.encode()))
                message = {k: v for k, v in message.items() if k != "_413"}
                message["headers"] = headers
                content_type = next((v for k, v in headers if k.lower() == b"content-type"), b"")
                if message["status"] >= 400 and content_type.startswith(b"application/json"):
                    state["start"] = message  # hold until the body shows whether to rewrite it
                    state["buffer"] = bytearray()
                    return
                state["started"] = True
                await send(message)
                return
            if message["type"] == "http.response.body" and state["start"] is not None:
                state["buffer"].extend(message.get("body", b""))
                if message.get("more_body"):
                    return
                start, body = state["start"], bytes(state["buffer"])
                state["start"] = None
                state["started"] = True
                body, headers = _backfill_envelope(start["status"], body, start["headers"])
                await send({**start, "headers": headers})
                await send({"type": "http.response.body", "body": body})
                return
            await send(message)

        if declared is not None and declared > limit:
            await respond_413()
            return

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    state["too_large"] = True
                    raise _TooLarge
            return message

        try:
            await self.app(scope, limited_receive, send_wrapped)
        except _TooLarge:
            if not state["started"]:
                state["started"] = True
                state["replaced"] = True
                await respond_413()
            # If the response already started we cannot change it; drop quietly.


def _backfill_envelope(status: int, body: bytes, headers: list) -> tuple[bytes, list]:
    try:
        payload = json.loads(body)
    except ValueError:
        return body, headers
    if not isinstance(payload, dict) or "error" in payload or "detail" not in payload:
        return body, headers
    payload["error"] = {
        "code": error_code(status),
        "message": _message_from_detail(payload["detail"], status),
    }
    new_body = json.dumps(payload).encode()
    headers = [(k, v) for k, v in headers if k.lower() != b"content-length"]
    headers.append((b"content-length", str(len(new_body)).encode()))
    return new_body, headers


async def _http_exception_handler(request: Request, exc: StarletteHTTPException):
    detail = exc.detail if exc.detail is not None else error_code(exc.status_code)
    return JSONResponse(
        error_body(exc.status_code, detail),
        status_code=exc.status_code,
        headers=getattr(exc, "headers", None),
    )


_MAX_ERRORS = 20
_MAX_LOC_CHARS = 100
_MAX_MSG_CHARS = 300


def _public_errors(exc: RequestValidationError) -> list[dict]:
    """What was wrong and where, without the value that was sent.

    The value can be megabytes long, or something JSON cannot carry (NaN, a lone
    surrogate), and it may be a password. The field and the reason are enough."""
    return [
        {
            "type": str(error.get("type", ""))[:_MAX_LOC_CHARS],
            "loc": [p if isinstance(p, int) else str(p)[:_MAX_LOC_CHARS] for p in error.get("loc", ())[:10]],
            "msg": str(error.get("msg", "Invalid request"))[:_MAX_MSG_CHARS],
        }
        for error in exc.errors()[:_MAX_ERRORS]
    ]


async def _validation_handler(request: Request, exc: RequestValidationError):
    # json.dumps escapes everything outside ASCII, so this can always be encoded.
    body = json.dumps(error_body(422, _public_errors(exc)))
    return Response(body, status_code=422, media_type="application/json")


async def _unhandled_handler(request: Request, exc: Exception):
    # The address as the program writes it ("DELETE /dns/allow/{domain}"), and no error in its
    # own words: a website can be in the address that was asked for and in the message.
    route = getattr(request.state, "homeradar_route", None) or f"{request.method} (no known address)"
    logger.error("Unhandled error on %s\n%s", route, without_words(exc))
    return JSONResponse(error_body(500, "Internal server error"), status_code=500)


def install_hardening(app: FastAPI) -> None:
    """Register handlers and the outermost middleware. Call after other middleware."""
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _validation_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _unhandled_handler)
    app.add_middleware(HardeningMiddleware)
