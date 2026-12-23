"""Every sentence the backend can show is known to the dashboard's translator.

The dashboard recognises backend text by its English wording (frontend/src/lib/backendText.js),
so a new or reworded sentence without Spanish would quietly show in English on a Spanish
screen. Three checks close that gap together:

* here: frontend/src/i18n/backend-sentences.json is what the backend writes today;
* here: no sentence in backend/ is missing from it, unless it is listed with a reason;
* frontend/src/lib/backendSentences.test.js: every sentence in it has a Spanish rendering.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
from pathlib import Path

import pytest

from backend.features import SentenceNotes
from tests.helpers_features import plant

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "frontend/src/i18n/backend-sentences.json"
GRADE_ACTIONS = ROOT / "frontend/src/components/GradeActions.jsx"

# Files whose sentences never reach the dashboard as they are, and why.
NOT_ON_SCREEN = {
    "backend/dns/hooks.py": "for the log",
    "backend/features/__init__.py": "for whoever writes a feature file, and for the log",
    "backend/alerts/digest_spanish.py": "the weekly email's Spanish itself",
    "backend/discovery/classifier_data.py": "tables of makers, models and ports",
    "backend/discovery/device_fingerprint.py": "technical evidence for a guess; the dashboard shows only the guess",
    "backend/discovery/mdns_scanner.py": "patterns and protocol text",
    "backend/discovery/oui_lookup.py": "names of makers",
    "backend/discovery/ssdp_scanner.py": "a network request",
    "backend/insights/kev_sample.py": "entries of the CISA catalog, quoted as published",
    "backend/monitor/household_grade.py": "GradeActions.jsx words the grade itself, from ids and numbers (checked below)",
    "backend/monitor/threat_intel.py": "raw facts from the reputation service, kept with the log entry",
}
# The same, for single sentences.
_EMAIL = "part of the weekly email; digest_spanish.py has its Spanish (tests/test_digest_spanish.py)"
_TECHNICAL = "the technical half of a problem; the friendly half beside it is what the dashboard shows"
_COMMAND_LINE = "printed by a command that restores or upgrades the database"
_LOG = "written to the log"
_CONSTANT = "the dashboard has its own wording for this setting or category"
_REASON = "the rule behind one lookup; the dashboard words the category instead"
_DEMO = "a name or note in the demo household"
_API = "read by programs that use the API, never by the dashboard"
_IMPACT = "the dashboard has its own wording for these totals"
_NOTE = "a marker in the event log; the timeline turns it into a sentence"
_FACT = "a name, a licence or a term of art"
_SERVICE = "the name of a help service; tests/test_essential_help.py checks its Spanish"
_CHECKED_AT = "the pages where an entry of the help list was confirmed; only programs read it"
_QUERY = "part of a database query"
NOT_ON_SCREEN_TEXT: dict[str, str] = {
    "the device took too long to answer": "the router checkup then reports the page as not answering",
    "no role can be given to a {}": _LOG,
    "Input should be {expected}": _API,
    "1: also list every step of the decision, in order": _API,
    "The next time it is that late": _API,
    "it is not known which WebSockets a {} has": _LOG,
    "{} (no known address)": _LOG,
    "backing off after a failed send": _LOG,
    "another worker holds this send": _LOG,
    "This week at a glance": _EMAIL,
    "Home Radar digest: security score": _EMAIL,
    "weekly security digest": _EMAIL,
    "Household security score:": _EMAIL,
    "Website lookups checked: {}": _EMAIL,
    "Dangerous website lookups stopped: {}": _EMAIL,
    "Ads and trackers blocked: {}": _EMAIL,
    "New devices: {}": _EMAIL,
    "- and {} more": _EMAIL,
    "- Others were removed from your list since": _EMAIL,
    "Open Home Radar to see the details.": _EMAIL,
    "New devices:          {}": _EMAIL,
    "Devices approved:     {}": _EMAIL,
    "Devices blocked:      {}": _EMAIL,
    "Alerts raised:        {}": _EMAIL,
    "Alerts resolved:      {}": _EMAIL,
    "Threats stopped:      {}": _EMAIL,
    "Trackers blocked:     {}": _EMAIL,
    "Protection changes:   {}": _EMAIL,
    "This week's action": _EMAIL,
    "Review pending devices and resolve open alerts.": _EMAIL,
    "Your network looks healthy. Keep device software and router firmware updated.": _EMAIL,
    "Open Home Radar:": _EMAIL,
    "Home Radar test email": _EMAIL,
    "This is a test email from Home Radar. Your email settings work.": _EMAIL,
    "Request body exceeds": _API,
    "Restart the appliance after applying DNS environment changes, test one client, then update the router DHCP DNS setting.": _API,
    "Cursor: items older than this": _API,
    "Cursor: items newer than this": _API,
    "Comma-separated kinds or groups": _API,
    "Origin not allowed": _API,
    "Pairing token required": _API,
    "Too many dashboard connections": _API,
    "Pairing token was revoked": _API,
    "database schema version": _COMMAND_LINE,
    "is newer than this release supports (": _COMMAND_LINE,
    "Private / randomized MAC": _FACT,
    "MB safety limit": _TECHNICAL,
    "list is larger than the": _TECHNICAL,
    "unexpected content type": _TECHNICAL,
    "download took too long": _TECHNICAL,
    "body is HTML": _TECHNICAL,
    "list has absurdly long lines": _TECHNICAL,
    "HomeRadar/0.3 blocklist updater": _TECHNICAL,
    "redirect without a destination": _TECHNICAL,
    "redirected to a non-HTTPS address": _TECHNICAL,
    "too many redirects": _TECHNICAL,
    "the list contained no usable domains": _TECHNICAL,
    "domains, far fewer than the": _TECHNICAL,
    "new list has": _TECHNICAL,
    "we already have": _TECHNICAL,
    "On for this new install: it makes Firefox and Apple devices keep using Home Radar's protection instead of their own private DNS.": _CONSTANT,
    "Off because Home Radar was already in use: turning it on can stop iCloud Private Relay and Firefox's built-in secure DNS working on your home network, so we leave that choice to you.": _CONSTANT,
    "You chose this setting.": _CONSTANT,
    "stops this device switching to its own private DNS": _CONSTANT,
    "public encrypted DNS service (would skip Home Radar's protection)": _CONSTANT,
    "GPL-3.0 (HaGeZi threat intelligence feeds)": _CONSTANT,
    "MIT (StevenBlack/hosts repository)": _CONSTANT,
    "MIT (StevenBlack/hosts)": _CONSTANT,
    "GPL-3.0 per the OISD project (check https://oisd.nl)": _CONSTANT,
    "Sites known to spread viruses or steal passwords. Always on.": _CONSTANT,
    "Advertising, tracking and spying-on-your-viewing-habits servers.": _CONSTANT,
    "Pornography and other adult-only websites.": _CONSTANT,
    "Online casinos, betting and poker sites.": _CONSTANT,
    "Facebook, Instagram, TikTok, Snapchat, X and similar apps.": _CONSTANT,
    "Game stores and online game services such as Steam, Roblox and Xbox.": _CONSTANT,
    "Video and music streaming such as Netflix, YouTube and Spotify.": _CONSTANT,
    "the downloaded list was empty": _CONSTANT,
    "unknown (check the list's website)": _CONSTANT,
    "device blocked by household": _REASON,
    "internet paused for device": _REASON,
    "custom device domain rule": _REASON,
    "a phone's own test of the Wi-Fi": _REASON,
    "advertising or tracking domain": _REASON,
    "blocked by Home Radar": _REASON,
    "DNS TCP read deadline exceeded": _LOG,
    "DNS TCP connection closed early": _LOG,
    "DNS upstream %s failed: %s": _LOG,
    "no valid reply before the deadline": _LOG,
    "TCP reply does not match the question": _LOG,
    "no valid DNS upstream is configured": _LOG,
    "timed out waiting for a shared DNS lookup": _LOG,
    "shared DNS lookup failed": _LOG,
    "-minute buckets with an allowed DNS lookup, household-timezone day (estimate)": _API,
    "Simulated household activity": _DEMO,
    "Simulated demo entry: always allow homework help": _DEMO,
    "Living room TV": _DEMO,
    "Samsung Electronics Co.,Ltd": _DEMO,
    "Amazon Technologies Inc.": _DEMO,
    "LCFC(HeFei) Electronics Technology co., ltd": _DEMO,
    "Wi-Fi router": _DEMO,
    "Simulated demonstration device": _DEMO,
    "Simulated: {} joined the network": _DEMO,
    "All data added here is simulated for demonstration.": _DEMO,
    "uses a private Wi-Fi address": _FACT,
    "smart home hub": _FACT,
    "The Trade Desk": _FACT,
    "Integral Ad Science": _FACT,
    "From a demo sample of CISA's catalog:": _CONSTANT,
    ". That doesn't mean this device is affected, but check for firmware updates.": _CONSTANT,
    "recent actively-exploited": _CONSTANT,
    "Check for firmware updates": _CONSTANT,
    "backup file not found:": _COMMAND_LINE,
    "cannot read ": _COMMAND_LINE,
    "integrity_check failed:": _COMMAND_LINE,
    "backup is missing tables:": _COMMAND_LINE,
    "not a readable SQLite database:": _COMMAND_LINE,
    "backup schema version": _COMMAND_LINE,
    "the blocklist server": _TECHNICAL,
    "Traceback (most recent call last)": _TECHNICAL,
    "The update failed unexpectedly.": _TECHNICAL,
    "No blocklist domains are loaded.": _TECHNICAL,
    "Living room camera": _DEMO,
    "Secrets such as the pairing token and email password are never included.": _API,
    "returned to quarantine": _NOTE,
    "none (now used by another device)": _NOTE,
    "Internet turned back on": _NOTE,
    "allowed by {}": _REASON,
    "scheduled pause {}-{}": _REASON,
    "upstream answered {}": _LOG,
    "{} (alias of {})": _REASON,
    "listener error: {}": _TECHNICAL,
    "{type} (private address)": _FACT,
    "ieee registration authority": _FACT,
    "Integrated Device Technology": _FACT,
    "{} is in use": _LOG,
    "HomeRadar on {}._http._tcp.local.": _FACT,
    "unknown kind: {}": _API,
    "not a valid date/time:": _API,
    "reverted to automatic name": _NOTE,
    "pass either before or after, not both": _API,
    "The week in numbers": _EMAIL,
    "Trust score changes:": _EMAIL,
    "{} stopped before anything was loaded": _IMPACT,
    "blocked to protect your privacy": _IMPACT,
    "watched over on your network": _IMPACT,
    "blocked for other reasons, such as bedtime or a way around protection": _IMPACT,
    "help that is always reachable": _REASON,
    "National Domestic Violence Hotline": _SERVICE,
    "love is respect (dating abuse, for teens)": _SERVICE,
    "The Trevor Project": _SERVICE,
    "AT&T Wi-Fi calling": _SERVICE,
    " and https://": _CHECKED_AT,
    "/safe-voice and the form it links to, https://": _CHECKED_AT,
    "COALESCE(threat_level, 'none') <> 'none'": _QUERY,
    "Protecting your home for": _IMPACT,
}

LOG_CALLS = {"debug", "info", "warning", "error", "exception", "critical", "print", "add_argument", "execute", "tell_now_and_then"}
API_DOCS = {"summary", "description", "response_description"}
SQL = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE FROM|CREATE|PRAGMA|WHERE|ORDER BY|LEFT JOIN|ALTER|VALUES)\b|^AND |GROUP BY|CASE WHEN|\bWHEN\b|[<>=] \?|IS NULL|FROM \(|\w IN \(")
# Regular expressions, lists of websites, web headers and column types are not prose either.
NOT_PROSE = re.compile(r"\|\S*\||\\\w|^(\S+\.\w{2,}\s+)+|^\w+/\w+;|'self'|=\(\)|^attachment;|^(TEXT|INTEGER) |_resolved = |^<\?xml|^%.*%$|^AS \w+|^(GET|POST|PUT|PATCH|DELETE) /\S*$")


SLOT = "{}"  # stands for the value an f-string fills in


@pytest.fixture(scope="module")
def generator():
    spec = importlib.util.spec_from_file_location("gen_backend_sentences", ROOT / "scripts/gen_backend_sentences.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _prose(path: Path) -> list[tuple[int, str]]:
    """(line, text) of each string in a file that reads like part of a sentence."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skip.add(id(node.value))  # a docstring
        if isinstance(node, ast.Call):
            called = getattr(node.func, "attr", getattr(node.func, "id", ""))
            silent = [node] if called in LOG_CALLS else []
            if isinstance(node.func, ast.Attribute):  # @router.get(..., summary=...)
                silent += [word.value for word in node.keywords if word.arg in API_DOCS]
            skip.update(id(part) for root in silent for part in ast.walk(root))
    found = []
    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.JoinedStr):
            # Read as a whole, so the few words around a name count as the sentence they are.
            skip.update(id(part) for part in node.values if isinstance(part, ast.Constant))
            skip.update(id(part) for value in node.values if isinstance(value, ast.FormattedValue)
                        and value.format_spec for part in ast.walk(value.format_spec))
            text = "".join(part.value if isinstance(part, ast.Constant) else SLOT for part in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        else:
            continue
        text = text.strip()
        words = len(re.findall(r"[A-Za-z']{2,}", text))
        if " " in text and words >= (2 if SLOT in text else 3) and not SQL.search(text) and not NOT_PROSE.search(text):
            found.append((node.lineno, text))
    return found


def _is_known(text: str, known: str) -> bool:
    """Whether a collected sentence contains this one, whatever stands in its slots."""
    return re.search(".+".join(re.escape(piece) for piece in text.split(SLOT)), known) is not None


def _exceptions_for(text: str) -> list[str]:
    return [entry for entry in NOT_ON_SCREEN_TEXT if entry in text or text in entry]


def test_the_sentence_list_is_current(generator):
    assert FIXTURE.read_text(encoding="utf-8") == generator.render(), (
        "The backend's sentences changed: run python3 scripts/gen_backend_sentences.py, "
        "then add the Spanish that frontend/src/lib/backendSentences.test.js asks for"
    )


def test_no_sentence_in_the_backend_is_missing_from_the_list(generator):
    known = "\n".join([*json.loads(FIXTURE.read_text(encoding="utf-8"))["sentences"], *generator.internal()])
    missing = []
    for path in sorted((ROOT / "backend").rglob("*.py")):
        name = path.relative_to(ROOT).as_posix()
        if name not in NOT_ON_SCREEN:
            missing += [f"{name}:{line}: {text}" for line, text in _prose(path)
                        if not _is_known(text, known) and not _exceptions_for(text)]
    assert missing == [], (
        "Make scripts/gen_backend_sentences.py collect these, or list them here with the reason "
        "no family will ever read them"
    )


def test_a_feature_brings_its_own_sentences(generator, monkeypatch):
    def told(_conn):
        yield "Dinner time starts now."

    plant(monkeypatch, None, "dinner_test", SENTENCES=SentenceNotes(
        samples={"dinner_minutes": ("30",)}, internal={"a note of the dinner test": "only a test"}, collect=told))
    assert "Dinner time starts now." in generator.from_real_functions()[0]
    assert generator.internal()["a note of the dinner test"] == "only a test"
    text = ast.parse('f"Dinner lasts {dinner_minutes} minutes."').body[0].value
    assert generator._wordings(text) == ["Dinner lasts 30 minutes."]


def test_the_exceptions_are_still_needed(generator):
    texts = {name: [text for _, text in _prose(ROOT / name)] for name in NOT_ON_SCREEN}
    assert [name for name, found in texts.items() if not found] == []
    written = [text for path in (ROOT / "backend").rglob("*.py") for _, text in _prose(path)]
    used = {entry for text in written for entry in _exceptions_for(text)}
    assert [entry for entry in NOT_ON_SCREEN_TEXT if entry not in used] == []


def test_the_dashboard_words_every_step_of_the_grade():
    """The grade is left out above because GradeActions.jsx has its own sentence for each step."""
    grade = (ROOT / "backend/monitor/household_grade.py").read_text(encoding="utf-8")
    ids = set(re.findall(r'(?:\badd\(\s*f?|"id": )"([a-z-]+)', grade))
    worded = GRADE_ACTIONS.read_text(encoding="utf-8")
    assert {"enable-dns", "review-device-", "more-improvements"} <= ids
    assert [action for action in sorted(ids) if f'"{action}"' not in worded] == []


def test_a_short_new_sentence_around_a_name_is_noticed(tmp_path):
    """Such as the ones timeline.py builds: the name is a slot, so few words are left."""
    source = tmp_path / "new.py"
    source.write_text('title = f"{who} went offline"\nother = f"{who} joined your network"\n', encoding="utf-8")
    known = "Den TV joined your network"
    assert [text for _, text in _prose(source) if not _is_known(text, known)] == ["{} went offline"]
