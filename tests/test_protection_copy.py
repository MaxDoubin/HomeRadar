"""The setup steps the server writes must all have a Spanish dictionary entry.

The dashboard translates server-written sentences by looking them up by their
English text (frontend/src/lib/backendText.js). A sentence reworded here without
its entry in frontend/src/i18n/es/backend-protection.js would silently show in
English on the Spanish page and on the printed setup sheet.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from backend import config, protection
from backend.db import models
from backend.monitor import address_guard

DICTIONARY = Path(__file__).resolve().parents[1] / "frontend/src/i18n/es/backend-protection.js"


def _has_entry(source: str, sentence: str) -> bool:
    if f"  {json.dumps(sentence, ensure_ascii=False)}: " in source:
        return True
    # Sentences glued together are translated one by one.
    parts = re.split(r"(?<=\.) (?=[A-Z])", sentence)
    return len(parts) > 1 and all(_has_entry(source, part) for part in parts)


def _setup_sentences(monkeypatch) -> list[str]:
    monkeypatch.setattr(protection, "lan_ipv4", lambda: "192.168.1.50")
    monkeypatch.setattr(config, "DNS_PORT", 5353)
    data = protection.setup_data()
    sentences = [data["port_note"].replace("5353", "{port}")]
    sentences += data["router_steps"]
    known_router = [step.replace("192.168.1.1 ", "{router} ") for step in protection.undo_steps("192.168.1.50", "192.168.1.1")["router"]]
    for steps in [*data["os_steps"].values(), *data["undo_steps"].values(), known_router]:
        sentences += steps
    for note in data["isp_notes"]:
        sentences += [note["title"], note["note"], *note["alternatives"]]
    return [sentence.replace("192.168.1.50", "{address}") for sentence in sentences]


def test_every_setup_sentence_has_a_spanish_entry(monkeypatch):
    source = DICTIONARY.read_text(encoding="utf-8")
    missing = [s for s in _setup_sentences(monkeypatch) if not _has_entry(source, s)]
    assert missing == []


def test_every_protection_headline_has_a_spanish_entry(monkeypatch):
    source = DICTIONARY.read_text(encoding="utf-8")
    listening, stopped = {"listening": True}, {"listening": False}
    covered, waiting = {"coverage": "covered"}, {"coverage": "not_covered"}
    monkeypatch.setattr(config, "DNS_ENABLED", True)
    cases = [
        protection.summarize([covered], stopped)[1],
        protection.summarize([], listening)[1],
        protection.summarize([covered] * 7, listening)[1].replace("7", "{total}"),
        protection.summarize([waiting] * 7, listening)[1].replace("7", "{total}"),
        protection.summarize([covered] * 3 + [waiting] * 4, listening)[1].replace("3", "{covered}").replace("7", "{total}"),
    ]
    cases += [protection.NO_NETWORK_HEADLINE, protection.WAITING_HEADLINE, protection.OVERDUE_HEADLINE]
    monkeypatch.setattr(config, "DNS_ENABLED", False)
    cases.append(protection.summarize([covered], listening)[1])
    assert [s for s in cases if not _has_entry(source, s)] == []
    moved = protection.moved_headline({"expected": "192.168.1.50", "address": "192.168.1.73"})
    assert _has_entry(source, moved.replace("192.168.1.50", "{old}").replace("192.168.1.73", "{new}"))


def test_every_setup_path_has_steps_that_undo_it(monkeypatch):
    """The rescue card prints these. A new kind of device needs its undo steps from day one."""
    monkeypatch.setattr(protection, "lan_ipv4", lambda: "192.168.1.50")
    data = protection.setup_data()
    assert set(data["undo_steps"]) == {"router", *data["os_steps"]}
    for path, steps in data["undo_steps"].items():
        assert 1 <= len(steps) <= 4, path
        assert any(word in " ".join(steps) for word in ("Automatic", "DHCP", "minus")), path  # really goes back


@pytest.mark.parametrize("router", ["192.168.1.1", None])
def test_the_first_undo_step_says_how_to_open_the_router_page(router):
    first, second = protection.undo_steps("192.168.1.50", router)["router"][:2]
    assert (router or "often 192.168.0.1 or 192.168.1.1") in first
    for help_with in ("web browser", "password", "sticker", "unplug the router"):
        assert help_with in first
    assert "Internet, WAN, LAN or DHCP" in second and "192.168.1.50" in second


@pytest.mark.parametrize("state, expected, typed", [
    ("moved", "192.168.1.50", "192.168.1.50"), ("may_change", None, "192.168.1.73"), ("unknown", "192.168.1.50", None),
])
def test_the_undo_steps_name_the_address_that_was_typed_in(state, expected, typed):
    address = None if state == "unknown" else "192.168.1.73"
    data = protection.setup_data({"state": state, "address": address, "expected": expected, "router": None})
    assert data["undo_address"] == typed and data["recommended_dns"] == address
    assert (typed or protection.NO_ADDRESS) in data["undo_steps"]["macos"][1]


def test_the_alert_the_page_tests_translate_is_the_one_the_server_writes():
    source = (DICTIONARY.parents[2] / "components/KeepAddress.test.jsx").read_text(encoding="utf-8")
    old, new = "192.168.1.50", "192.168.1.73"
    for text in (
        address_guard.alert_text(old, new, other_connection=True), address_guard.alert_text(old, new, used=False),
        address_guard.alert_text(old, "10.0.0.9", other_network=True),
    ):
        assert json.dumps(text) in source


@pytest.mark.parametrize("reading, message", [
    (address_guard.Reading("hidden"), "container"), (address_guard.Reading("no_network"), "isn't connected"),
    (address_guard.Reading("ok", "192.168.1.73"), "changed again"),
])
def test_every_reason_for_not_confirming_has_a_spanish_entry(patched_db, monkeypatch, reading, message):
    monkeypatch.setattr(address_guard, "read_network", lambda prefer=(): reading)
    with models.get_conn(patched_db) as conn, pytest.raises(address_guard.CannotConfirm, match=message) as caught:
        address_guard.confirm(conn, "192.168.1.50")
    assert _has_entry(DICTIONARY.read_text(encoding="utf-8"), str(caught.value))
