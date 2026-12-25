"""Sentences that once promised something Home Radar does not do must not come back.

Each entry was read by families and was untrue. The behaviour it now has to match is
proved next to it where that is short, and in tests/test_promises.py for the rest.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from backend.dns.decision import QueryContext, decide

ROOT = Path(__file__).resolve().parents[1]

# phrase (any case) -> why it was wrong
UNTRUE = {
    "rules for bedtime and paused devices still apply": "an allowed site opens at bedtime",
    "keeps working if home radar": "devices that use it cannot open websites without it",
    "internet keeps working once devices fall back": "setup leaves no other DNS server",
    "clients fall back to another dns server": "setup leaves no other DNS server",
    "the internet itself keeps working": "websites stop opening",
    "it will lose access to your network": "a blocked device stays on the Wi-Fi",
    "cuts off its web access": "only website lookups are refused",
    "cut off its web access": "only website lookups are refused",
    "cut off this device's internet access": "only website lookups are refused",
    "can no longer use your internet connection": "only website lookups are refused",
    "answered instead of the internet": "the lookup is refused, nothing is answered",
    "every device on your network is covered": "own DNS settings and VPNs skip it",
    "every device is covered": "own DNS settings and VPNs skip it",
    "checking every website they try to reach": "only lookups that come to Home Radar",
    "automatically each night": "the clean-up runs about once an hour",
    "only when you ask for an update": "the CISA list refreshes weekly",
    "will retry automatically": "a refresh with automatic updates off is not retried",
    "one-tap fix": "most alerts have advice, not a button",
    "counts of devices and alerts": "the email names devices and alerts",
    "only be alerted about new devices": "there are other alerts",
    "and one tip": "the weekly email has never carried a tip",
    "offline until": "at bedtime a device stays on the Wi-Fi and allowed sites open",
    "goes offline at": "at bedtime a device stays on the Wi-Fi and allowed sites open",
    "back online at": "at bedtime a device stays on the Wi-Fi and allowed sites open",
    "dangerous connection": "a lookup is stopped, before any connection exists",
    "blocked from your network": "a blocked device stays on the Wi-Fi",
    "a rule has changed since": "nobody checked that; a bedtime may simply have ended",
    "so every device uses it": "own DNS settings and VPNs skip it",
    "clear the address the summary": "the address can also come from the environment",
}
# The same promises in Spanish.
UNTRUE_ES = [
    "las reglas de hora de dormir y de dispositivos en pausa siguen aplicándose",
    "perderá el acceso a tu red",
    "ya no puede usar tu conexión a internet",
    "le cortará el acceso a internet",
    "quedan cubiertos todos los dispositivos",
    "sin poder abrir páginas por un rato",
    "amenazas bloqueadas y un consejo",
    "sin conexión hasta",
    "sin conexión desde",
    "de nuevo en línea a las",
    "conexiones peligrosas",
    "una regla cambió desde entonces",
    "para que todos los dispositivos lo usen",
    "este equipo",
]


# Version 1 stored this sentence in its first alert, so an updated home still needs its Spanish.
STILL_IN_OLD_ALERTS = "ones you recognize; you will only be alerted about new devices from now on."


def _texts():
    for pattern in ("frontend/src/**/*.js*", "kiosk/*", "backend/**/*.py", "docs/*.md", "docs/es/*.md",
                    "mobile/**/*.kt", "mobile/**/*.swift", "README*.md", "SECURITY.md"):
        for path in ROOT.glob(pattern):
            if path.is_file() and ".test." not in path.name and "node_modules" not in path.parts:
                # Joined lines, so a sentence wrapped in a document or a string is found too.
                text = path.read_text(encoding="utf-8", errors="replace")
                if path.parent.name in ("es", "i18n"):  # what the dashboard can translate
                    text = text.replace(STILL_IN_OLD_ALERTS, "")
                yield path.relative_to(ROOT), re.sub(r'["\s]+', " ", text).lower()


@pytest.fixture(scope="module")
def texts():
    found = list(_texts())
    assert len(found) > 100
    return found


@pytest.mark.parametrize("phrase", [*UNTRUE, *UNTRUE_ES])
def test_an_untrue_sentence_has_not_come_back(texts, phrase):
    assert [str(path) for path, text in texts if phrase in text] == []




@pytest.mark.parametrize("paused, opens", [(False, True), (True, False)])
def test_an_allowed_site_opens_at_bedtime_but_never_during_a_pause(paused, opens):
    """What the always-allowed list, the bedtime forms and both guides now say."""
    policy = {
        "internet_enabled": 0 if paused else 1, "allowed_domains": ["homework.example"],
        "blocked_domains": [], "block_start": "21:00", "block_end": "07:00",
    }
    night = datetime(2026, 1, 5, 23, 0, tzinfo=timezone.utc)

    def ask(name):
        return decide(QueryContext(domain=name, query_type="A", policy=policy, now=night, settings={}))

    assert ask("other.example").blocked is True  # it really is bedtime
    assert ask("homework.example").blocked is (not opens)
