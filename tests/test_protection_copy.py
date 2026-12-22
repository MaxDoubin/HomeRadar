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

from backend import config, protection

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
    for steps in data["os_steps"].values():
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
