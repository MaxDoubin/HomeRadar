"""The token is never accepted from, or kept in, a cookie.

Browsers send cookies to every port of the same host, so any other program's web
server on the appliance would receive the token with each request.
"""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


@pytest.fixture
def laptop(app):
    """A browser on another computer: the appliance's own screen needs no token here."""
    with TestClient(app, client=("192.168.1.50", 50000)) as remote:
        yield remote


def test_a_cookie_is_not_a_credential(laptop, auth_token):
    laptop.cookies.set("homeradar_token", auth_token)
    assert laptop.post("/trust/recalculate").status_code == 401
    assert laptop.get("/dashboard").status_code == 401
    with pytest.raises(WebSocketDisconnect) as closed, laptop.websocket_connect("/ws") as ws:
        ws.receive_json()
    assert closed.value.code == 4401


def test_the_dashboard_offers_its_token_as_a_protocol(laptop, auth_token):
    with laptop.websocket_connect("/ws", subprotocols=["homeradar", auth_token]) as ws:
        assert ws.accepted_subprotocol == "homeradar"  # the token is not sent back
        assert ws.receive_json()["type"] == "snapshot"


@pytest.mark.parametrize("protocols", [["homeradar", "wrong"], ["homeradar"], ["other", "x"], ["homeradar", "a", "b"]])
def test_a_wrong_protocol_token_is_refused(laptop, auth_token, protocols):
    with pytest.raises(WebSocketDisconnect) as closed, laptop.websocket_connect("/ws", subprotocols=protocols) as ws:
        ws.receive_json()
    assert closed.value.code == 4401
