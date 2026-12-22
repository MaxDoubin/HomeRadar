"""The setup steps the server writes must all have a Spanish dictionary entry.

The dashboard translates server-written sentences by looking them up by their
English text (frontend/src/lib/serverText.js). A sentence reworded here without
its entry in frontend/src/i18n/es/protection-server.js would silently show in
English on the Spanish page and on the printed setup sheet.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend import config, protection
from backend.db import models
from backend.monitor import address_guard

DICTIONARY = Path(__file__).resolve().parents[1] / "frontend/src/i18n/es/protection-server.js"


def _has_entry(source: str, sentence: str) -> bool:
    return f"  {json.dumps(sentence, ensure_ascii=False)}: " in source


def _setup_sentences(monkeypatch) -> list[str]:
    monkeypatch.setattr(protection, "lan_ipv4", lambda: "192.168.1.50")
    monkeypatch.setattr(config, "DNS_PORT", 5353)
    data = protection.setup_data()
    sentences = [data["port_note"].replace("5353", "{port}")]
    sentences += data["router_steps"]
    for steps in [*data["os_steps"].values(), *data["undo_steps"].values()]:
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


@pytest.mark.parametrize("reading, message", [
    (address_guard.Reading("hidden"), "container"), (address_guard.Reading("no_network"), "isn't connected"),
    (address_guard.Reading("ok", "192.168.1.73"), "changed again"),
])
def test_every_reason_for_not_confirming_has_a_spanish_entry(patched_db, monkeypatch, reading, message):
    monkeypatch.setattr(address_guard, "read_network", lambda prefer=(): reading)
    with models.get_conn(patched_db) as conn, pytest.raises(address_guard.CannotConfirm, match=message) as caught:
        address_guard.confirm(conn, "192.168.1.50")
    assert _has_entry(DICTIONARY.read_text(encoding="utf-8"), str(caught.value))
