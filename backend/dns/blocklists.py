"""Blocklist normalization, matching, persistence, and safe remote updates."""
from __future__ import annotations

import ipaddress
import logging
import os
import re
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from backend import config
from backend.tls import https_context as _https_context

logger = logging.getLogger("homeradar.blocklists")

_IGNORED_HOSTS = {"localhost", "localhost.localdomain", "local", "broadcasthost"}
_HOSTS_FILE_ADDRESSES = {
    str(ipaddress.IPv4Address(0)),
    str(ipaddress.IPv4Address(0x7F000001)),
    str(ipaddress.IPv6Address(0)),
    "::1",
}


_FAST_NAME = re.compile(r"[a-z0-9_-]{1,63}(?:\.[a-z0-9_-]{1,63})+")
_LABEL_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-_")
_MAX_NAME = 253
_MAX_QUERY_LABELS = 127


def _canon_label(label: str) -> str | None:
    """Canonical (lowercase, punycode) form of one DNS label, or None if unusable."""
    label = label.lower()
    if not label or len(label) > 63:
        return None
    if not label.isascii():
        try:
            label = label.encode("idna").decode("ascii").lower()
        except (UnicodeError, ValueError):
            return None
        if not label or len(label) > 63:
            return None
    if set(label) - _LABEL_CHARS:
        return None
    return label


def normalize_domain(value: str) -> str | None:
    """Strict canonical form of a list entry or admin-typed domain, else None.

    Lowercases, drops a trailing dot, punycode-encodes non-ASCII labels. Anything
    with an unusable label is rejected outright (use ``query_suffixes`` for names
    seen on the wire, which must fail closed instead).
    """
    domain = value.strip().lower().rstrip(".")
    if not domain or domain.startswith(("#", "!", "[")):
        return None
    if "://" in domain or len(domain) > 4 * _MAX_NAME:
        return None
    if _FAST_NAME.fullmatch(domain) is None:
        labels = [_canon_label(label) for label in domain.split(".")]
        if any(label is None for label in labels):
            return None
        domain = ".".join(labels)  # type: ignore[arg-type]
    if len(domain) > _MAX_NAME:
        return None
    try:
        ipaddress.ip_address(domain)
        return None
    except ValueError:
        pass
    if domain in _IGNORED_HOSTS or "." not in domain:
        return None
    return domain


def query_suffixes(name: str, strict: bool = False) -> list[str]:
    """Every parent suffix of a queried name, longest first, for blocklist matching.

    Fail-closed: labels that cannot appear in a listed domain (spaces, ``*``, empty
    labels, over-long labels, odd bytes) are ignored rather than making the whole
    name "not blocked", so ``x y.evil.com`` and ``*.evil.com`` still match
    ``evil.com``. Case, a trailing dot and non-ASCII (IDNA) labels are normalised.
    A suffix is only ever built from clean labels to the right of the last bad one.

    With ``strict=True`` (used for allow-list matching) any unusable label makes the
    result empty, so a malformed name can never be allowed.
    """
    domain = name.strip().lower().rstrip(".")
    if _FAST_NAME.fullmatch(domain) is not None:
        labels = domain.split(".")
    else:
        raw = domain.split(".")[-_MAX_QUERY_LABELS:]
        labels = []
        for raw_label in raw:
            label = _canon_label(raw_label)
            if label is None:
                if strict:
                    return []
                labels = []  # drop everything left of an unusable label
            else:
                labels.append(label)
    if len(labels) < 2:
        return []
    if labels[-1].isdigit():  # a numeric "TLD" means an IP literal, not a hostname
        return []
    suffixes: list[str] = []
    for index in range(len(labels) - 1):
        candidate = ".".join(labels[index:])
        if len(candidate) <= _MAX_NAME:
            suffixes.append(candidate)
    return suffixes


_MAX_LINE = 2048
_INLINE_COMMENT = re.compile(r"\s#.*$")
_ADBLOCK_RULE = re.compile(r"\|\|([^/^$|*?\s]+)(?:\^)?(?:\$([a-z,~-]+))?")
# Pure "block this domain" options only. Anything else ($third-party, $script,
# $domain=..., $removeparam ...) limits a rule to some requests, so applying it to
# the whole domain would over-block.
_SAFE_OPTIONS = {"important", "all"}


def parse_blocklist_rules(text: str) -> tuple[set[str], set[str]]:
    """Parse a downloaded list into ``(blocked, exceptions)``.

    Accepted: hosts lines (``0.0.0.0 ads.example``), plain domain lines, wildcard
    ``*.domain`` and adblock ``||domain^`` (optionally ``$important`` / ``$all``).
    ``@@||domain^`` exception rules are returned separately and apply to that exact
    domain only. Ignored on purpose: comments (``#`` after whitespace, ``!``, ``[``
    headers), cosmetic rules (``##``, ``#@#``, ``#?#``, ``domain##sel``), regex and
    URL-path rules, other option-limited rules, over-long lines, and lines of
    several words that are not a hosts entry (they are prose, not domains).
    """
    blocked: set[str] = set()
    exceptions: set[str] = set()
    for raw_line in text.splitlines():
        if len(raw_line) > _MAX_LINE:
            continue
        line = _INLINE_COMMENT.sub("", raw_line).strip()
        if not line or line[0] in "#![;/":
            continue
        if "#" in line:  # cosmetic rule such as example.com##.banner
            continue
        exception = line.startswith("@@")
        if exception:
            line = line[2:]
            if not line.startswith("||"):
                continue
        if line.startswith("||"):
            match = _ADBLOCK_RULE.fullmatch(line)
            if not match:
                continue
            options = match.group(2)
            if options and not set(options.split(",")) <= _SAFE_OPTIONS:
                continue
            domain = normalize_domain(match.group(1))
            if domain:
                (exceptions if exception else blocked).add(domain)
            continue
        if "$" in line:
            continue
        fields = line.split()
        if fields[0] in _HOSTS_FILE_ADDRESSES:
            candidates = fields[1:]
        elif len(fields) == 1:
            candidates = fields
        else:
            continue
        for candidate in candidates:
            if candidate.startswith("*."):
                candidate = candidate[2:]
            domain = normalize_domain(candidate)
            if domain:
                blocked.add(domain)
    return blocked, exceptions


def parse_blocklist(text: str) -> set[str]:
    blocked, exceptions = parse_blocklist_rules(text)
    return blocked - exceptions


@dataclass(frozen=True)
class UpdateResult:
    source: str
    domain_count: int
    status: str
    error: str | None = None
    friendly_error: str | None = None


def friendly_update_error(source: str, exc: BaseException) -> str:
    """Describe a failed blocklist download in words a household can act on."""
    host = urllib.parse.urlsplit(source).hostname or source
    if isinstance(exc, urllib.error.HTTPError):
        return f"{host} answered with an error (HTTP {exc.code}). We'll try again later."
    if isinstance(exc, ValueError):
        return "This blocklist address isn't a valid HTTPS link."
    return f"Couldn't reach {host}. Check the internet connection."


def summarize_update(results: list[UpdateResult], domain_count: int) -> dict:
    failed = [result for result in results if result.status != "ok"]
    if not failed:
        message = f"Blocklists updated. Blocking {domain_count:,} known bad domains."
    elif len(failed) == len(results):
        message = (
            "Couldn't update the blocklists just now, so the previous list "
            f"({domain_count:,} domains) is still protecting you. We'll retry automatically."
        )
    else:
        message = (
            f"Updated {len(results) - len(failed)} of {len(results)} blocklists. "
            "Domains from the sources we couldn't reach were kept from the previous list."
        )
    return {
        "ok": not failed,
        "message": message,
        "domain_count": domain_count,
        "sources": [
            {
                "url": result.source,
                "ok": result.status == "ok",
                "domain_count": result.domain_count,
                "error_friendly": result.friendly_error,
                "error_detail": result.error,
            }
            for result in results
        ],
    }


def _validated_https_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("blocklist sources must use an absolute HTTPS URL")
    if parsed.username or parsed.password:
        raise ValueError("blocklist source URLs must not contain credentials")
    return urllib.parse.urlunsplit(parsed)


class BlocklistManager:
    """Thread-safe exact and parent-domain matcher."""

    category = "ads_trackers"
    source_name = "community blocklist"

    def __init__(self, path: Path = config.BLOCKLIST_PATH):
        self.path = Path(path)
        self._domains: set[str] = set()
        self._lock = threading.RLock()
        self.load()

    @property
    def count(self) -> int:
        with self._lock:
            return len(self._domains)

    def sample_domains(self, limit: int = 3) -> list[str]:
        """A few listed domains (stable order), for self-tests."""
        with self._lock:
            return sorted(self._domains)[:limit]

    def load(self) -> int:
        if not self.path.exists():
            return 0
        domains = parse_blocklist(self.path.read_text(errors="replace"))
        with self._lock:
            self._domains = domains
        return len(domains)

    def is_blocked(self, domain: str) -> bool:
        return self.matched_rule(domain) is not None

    def matched_rule(self, domain: str) -> str | None:
        """The listed domain (the name itself or a parent) that matches, if any."""
        suffixes = query_suffixes(domain)
        with self._lock:
            for candidate in suffixes:
                if candidate in self._domains:
                    return candidate
        return None

    def match(self, domain: str):
        """Describe a hit as a decision-pipeline BlockMatch (None when not listed).

        The merged community list is mostly advertising and tracker domains, so a hit
        is ADS_TRACKERS unless a dedicated threat list says otherwise (see the
        category lists). Tracker-catalog matches are always ADS_TRACKERS.
        """
        from backend.dns.decision import BlockMatch

        rule = self.matched_rule(domain)
        if rule is None:
            return None
        return BlockMatch(self.category, self.source_name, rule)

    def replace(self, domains: set[str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(sorted(domains)) + "\n"
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=".blocklist-", dir=self.path.parent, text=True
        )
        try:
            with os.fdopen(file_descriptor, "w") as handle:
                handle.write(content)
            Path(temporary_name).replace(self.path)
        finally:
            temporary = Path(temporary_name)
            if temporary.exists():
                temporary.unlink()
        with self._lock:
            self._domains = set(domains)

    def update(self, urls: list[str] | None = None, timeout: float = 30) -> list[UpdateResult]:
        merged: set[str] = set()
        results: list[UpdateResult] = []
        context = _https_context()
        for source in urls or config.BLOCKLIST_URLS:
            try:
                url = _validated_https_url(source)
                request = urllib.request.Request(
                    url, headers={"User-Agent": "HomeRadar/0.3 blocklist updater"}
                )
                with urllib.request.urlopen(  # nosec B310
                    request, timeout=timeout, context=context
                ) as response:
                    text = response.read(50_000_000).decode("utf-8", "replace")
                domains = parse_blocklist(text)
                merged.update(domains)
                results.append(UpdateResult(source, len(domains), "ok"))
            except Exception as exc:
                logger.warning("Blocklist update failed for %s: %s", source, exc)
                results.append(
                    UpdateResult(
                        source, 0, "error", str(exc)[:500], friendly_update_error(source, exc)
                    )
                )
        if merged:
            if any(result.status != "ok" for result in results):
                # A source that failed this time must not silently lose the
                # domains it contributed before, so keep the previous list too.
                with self._lock:
                    merged |= self._domains
            self.replace(merged)
        return results


def record_update_results(conn, results: list[UpdateResult]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        """INSERT INTO blocklist_metadata (source, domain_count, status, error, updated_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(source) DO UPDATE SET
               domain_count = excluded.domain_count,
               status = excluded.status,
               error = excluded.error,
               updated_at = excluded.updated_at""",
        [(result.source, result.domain_count, result.status, result.error, now) for result in results],
    )
