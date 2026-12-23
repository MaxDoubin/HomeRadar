"""The setup steps the server writes must all have a Spanish dictionary entry.

The dashboard translates server-written sentences by looking them up by their
English text (frontend/src/lib/serverText.js). A sentence reworded here without
its entry in frontend/src/i18n/es/protection-server.js would silently show in
English on the Spanish page and on the printed setup sheet.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from backend import config, protection

DICTIONARY = Path(__file__).resolve().parents[1] / "frontend/src/i18n/es/protection-server.js"


def _has_entry(source: str, sentence: str) -> bool:
    return f"  {json.dumps(sentence, ensure_ascii=False)}: " in source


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


def test_every_self_test_sentence_has_a_spanish_entry():
    """Every sentence in the self-test functions, not only those one run happens to show."""
    import ast
    import inspect

    source = DICTIONARY.read_text(encoding="utf-8")
    sentences = {protection._NOT_ANSWERING}
    for function in (protection._ask, protection._test_allowed, protection._test_blocked, protection._run_self_test):
        tree = ast.parse(inspect.getsource(function))
        docstring = ast.get_docstring(tree.body[0], clean=False)
        sentences |= {
            node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and node.value != docstring and node.value.endswith(".")
        }
    sentences.discard("Self-test lookup failed")
    assert len(sentences) > 12
    assert [s for s in sorted(sentences) if not _has_entry(source, s)] == []


def test_every_reason_allowing_will_not_help_has_a_spanish_entry():
    from backend.api import protection_routes

    source = DICTIONARY.read_text(encoding="utf-8")
    sentences = [*protection_routes._HELD_EXPLANATIONS.values(), protection_routes._LEADS_TO_DANGER]
    assert [s for s in sentences if not _has_entry(source, s)] == []


def test_every_outside_connection_sentence_has_a_spanish_entry(db_path):
    from backend import privacy
    from backend.db import models

    source = (DICTIONARY.parent / "server-text.js").read_text(encoding="utf-8")
    sentences = set()
    with models.get_conn(db_path) as conn:
        # What the weekly email says depends on whether it is set up, and switched on.
        for mail, weekly in ((None, "true"), ("on", "true"), ("on", "false")):
            models.set_settings(
                conn,
                {"digest_enabled": weekly}
                if not mail
                else {
                    "digest_enabled": weekly,
                    "smtp_host": "mail.example.test",
                    "smtp_from": "radar@example.test",
                    "smtp_to": "home@example.test",
                },
            )
            answer = privacy.build_connections(conn)
            connections = answer["connections"]
            sentences |= {
                item[field]
                for item in connections
                for field in ("purpose", "data_sent", "how_to_disable")
            }
            sentences |= {re.sub(r"\([^()]*\)$", "({host})", item["name"]) for item in connections}
            sentences |= set(answer["never_sent"])
    assert any("untick" in s for s in sentences) and any("switched off" in s for s in sentences)
    assert [s for s in sorted(sentences) if not _has_entry(source, s)] == []
