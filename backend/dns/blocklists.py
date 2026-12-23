"""Blocklist normalization, matching, persistence, and safe remote updates."""
from __future__ import annotations

import heapq
import ipaddress
import logging
import os
import re
import tempfile
import threading
import time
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
    if domain.rsplit(".", 1)[1].isdigit():
        # A numeric "TLD" ("999.999.999.999", "1.2.3.04") is a mangled IP literal, not
        # a hostname. Lookups never match such a name (query_suffixes), so accepting
        # it would only store an entry that can never fire.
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
    if isinstance(exc, UnsafeListError):
        return exc.friendly
    if isinstance(exc, urllib.error.HTTPError):
        return f"{host} answered with an error (HTTP {exc.code}). We'll try again later."
    if isinstance(exc, ValueError):
        return "This blocklist address isn't a valid HTTPS link."
    return f"Couldn't reach {host}. Check the internet connection."


class UnsafeListError(ValueError):
    """A downloaded list was refused (too big, wrong type, bad redirect...)."""

    def __init__(self, detail: str, friendly: str):
        super().__init__(detail)
        self.friendly = friendly


MAX_DOWNLOAD_BYTES = 50_000_000
MAX_REDIRECTS = 5
DOWNLOAD_DEADLINE_SECONDS = 180
_CHUNK = 65_536
_MAX_SNIFFED_LINE = 4096
# Refuse to replace a list with one under this share of its previous size ...
MIN_SIZE_RATIO = 0.2
# ... but only once the previous list is big enough for the ratio to mean something.
MIN_PREVIOUS_FOR_RATIO = 50
RELOAD_CHECK_SECONDS = 5.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects inside urllib; ``fetch_list_text`` does it, https only."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open_once(request, timeout, context):
    """One HTTPS request without redirect handling (the test seam for downloads)."""
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=context), _NoRedirect
    )
    return opener.open(request, timeout=timeout)  # nosec B310 - https validated by caller


def _too_big() -> UnsafeListError:
    return UnsafeListError(
        f"list is larger than the {MAX_DOWNLOAD_BYTES // 1_000_000} MB safety limit",
        "That blocklist is bigger than the safety limit, so it was ignored.",
    )


def _read_capped(response, max_bytes: int, deadline: float) -> bytes:
    headers = getattr(response, "headers", None)
    if headers is not None:
        content_type = (headers.get("Content-Type") or "").lower()
        if content_type.startswith(("text/html", "application/xhtml")):
            raise UnsafeListError(
                f"unexpected content type {content_type}",
                "That address returned a web page, not a blocklist.",
            )
        try:
            declared = int(headers.get("Content-Length") or 0)
        except ValueError:
            declared = 0
        if declared > max_bytes:
            raise _too_big()
    body = bytearray()
    while True:
        chunk = response.read(_CHUNK)
        if not chunk:
            break
        body += chunk
        if len(body) > max_bytes:
            raise _too_big()
        if time.monotonic() > deadline:
            raise UnsafeListError(
                "download took too long", "That blocklist downloaded too slowly. We'll retry."
            )
    return bytes(body)


def _check_text_is_a_list(text: str) -> None:
    head = text[:2048].lstrip().lower()
    if head.startswith(("<!doctype html", "<html")) or "<html" in head[:512]:
        raise UnsafeListError("body is HTML", "That address returned a web page, not a blocklist.")
    if not text.strip():
        raise UnsafeListError("empty body", "That blocklist was empty, so it was ignored.")
    for line in text[:200_000].splitlines()[:200]:
        if len(line) > _MAX_SNIFFED_LINE:
            raise UnsafeListError(
                "list has absurdly long lines", "That file doesn't look like a blocklist."
            )
    if "\n" not in text and len(text) > _MAX_SNIFFED_LINE:
        raise UnsafeListError(
            "list has absurdly long lines", "That file doesn't look like a blocklist."
        )


def fetch_list_text(
    url: str,
    timeout: float = 30,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    deadline_seconds: float = DOWNLOAD_DEADLINE_SECONDS,
) -> str:
    """Download one list safely: HTTPS only (also across redirects), size-capped
    without truncating, total deadline, and not an HTML page. Raises on anything odd."""
    deadline = time.monotonic() + deadline_seconds
    current = _validated_https_url(url)
    context = _https_context()
    for _hop in range(MAX_REDIRECTS + 1):
        request = urllib.request.Request(
            current, headers={"User-Agent": "HomeRadar/0.3 blocklist updater"}
        )
        try:
            response = _open_once(request, timeout=timeout, context=context)
        except urllib.error.HTTPError as exc:
            if exc.code not in (301, 302, 303, 307, 308):
                raise
            location = exc.headers.get("Location") if exc.headers else None
            exc.close()
            if not location:
                raise UnsafeListError(
                    "redirect without a destination", "That address redirected nowhere."
                ) from exc
            target = urllib.parse.urljoin(current, location)
            if urllib.parse.urlsplit(target).scheme.lower() != "https":
                raise UnsafeListError(
                    "redirected to a non-HTTPS address",
                    "That address tried to send us to an insecure link, so it was ignored.",
                ) from exc
            current = _validated_https_url(target)
            continue
        with response:
            data = _read_capped(response, max_bytes, deadline)
        text = data.decode("utf-8", "replace")
        _check_text_is_a_list(text)
        return text
    raise UnsafeListError("too many redirects", "That address redirected too many times.")


def too_small_to_swap(previous: int, new: int) -> bool:
    """True when a fresh list is suspiciously smaller than the one it would replace."""
    return previous >= MIN_PREVIOUS_FOR_RATIO and new < previous * MIN_SIZE_RATIO


def _file_stamp(path: Path) -> tuple[int, int] | None:
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_mtime_ns, info.st_size


def summarize_update(results: list[UpdateResult], domain_count: int) -> dict:
    failed = [result for result in results if result.status != "ok"]
    if not failed:
        message = f"Blocklists updated. Blocking {domain_count:,} known bad domains."
    elif len(failed) == len(results) and domain_count == 0:
        message = (
            "The blocklists couldn't be downloaded. Check that this computer is online. "
            "Home Radar keeps trying by itself."
        )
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
        self._update_lock = threading.Lock()
        self._update_generation = 0
        self._last_results: list[UpdateResult] | None = None
        self._stamp: tuple[int, int] | None = None
        self._next_check = 0.0
        self._reloading = False
        # Reported by /blocklists; the updater loop fills in the schedule.
        self.last_update: dict | None = None
        self.next_retry_at: str | None = None
        self.next_update_at: str | None = None
        self.load()

    @property
    def count(self) -> int:
        with self._lock:
            return len(self._domains)

    def sample_domains(self, limit: int = 3) -> list[str]:
        """A few listed domains (stable order), for self-tests."""
        with self._lock:
            return heapq.nsmallest(limit, self._domains)

    def load(self) -> int:
        stamp = _file_stamp(self.path)
        if stamp is None:
            return 0
        domains = parse_blocklist(self.path.read_text(errors="replace"))
        with self._lock:
            self._domains = domains
            self._stamp = stamp
        return len(domains)

    def file_age_seconds(self) -> float | None:
        """Seconds since the list file was last written (None when it doesn't exist)."""
        stamp = _file_stamp(self.path)
        return None if stamp is None else max(0.0, time.time() - stamp[0] / 1e9)

    # -- picking up a file rewritten by another process (systemd timer, scripts)
    def reload_if_changed(self) -> bool:
        """Re-read the list file if it changed on disk. Safe against ``replace``."""
        stamp = _file_stamp(self.path)
        with self._lock:
            if stamp is None or stamp == self._stamp:
                return False
            expected = self._stamp
        domains = parse_blocklist(self.path.read_text(errors="replace"))
        with self._lock:
            if self._stamp != expected:  # replace() swapped in newer data meanwhile
                return False
            self._domains = domains
            self._stamp = stamp
        logger.info("Blocklist file changed on disk; reloaded %d domains", len(domains))
        return True

    def _reload_worker(self) -> None:
        try:
            self.reload_if_changed()
        except Exception:
            logger.exception("Blocklist reload failed")
        finally:
            self._reloading = False

    def _maybe_reload(self) -> None:
        """Cheap hot-path check: one clock read, and a stat at most every few seconds.
        A changed file is parsed on a background thread so DNS never stalls."""
        now = time.monotonic()
        if now < self._next_check:
            return
        self._next_check = now + RELOAD_CHECK_SECONDS
        stamp = _file_stamp(self.path)
        if stamp is None or stamp == self._stamp or self._reloading:
            return
        self._reloading = True
        threading.Thread(target=self._reload_worker, daemon=True).start()

    def is_blocked(self, domain: str) -> bool:
        return self.matched_rule(domain) is not None

    def matched_rule(self, domain: str) -> str | None:
        """The listed domain (the name itself or a parent) that matches, if any."""
        self._maybe_reload()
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
            self._stamp = _file_stamp(self.path)

    def update(
        self, urls: list[str] | None = None, timeout: float = 30, force: bool = False
    ) -> list[UpdateResult]:
        """Download and merge the lists. Concurrent callers are serialised: a caller
        that had to wait gets the results of the update that ran meanwhile."""
        generation = self._update_generation
        with self._update_lock:
            if self._update_generation != generation and self._last_results is not None:
                return list(self._last_results)
            results = self._update(urls, timeout, force)
            self._last_results = results
            self._update_generation += 1
        self.last_update = {
            "at": datetime.now(timezone.utc).isoformat(),
            "ok": bool(results) and all(r.status == "ok" for r in results),
            "message": summarize_update(results, self.count)["message"],
        }
        return list(results)

    def _update(self, urls: list[str] | None, timeout: float, force: bool) -> list[UpdateResult]:
        merged: set[str] = set()
        results: list[UpdateResult] = []
        for source in urls or config.BLOCKLIST_URLS:
            try:
                domains = parse_blocklist(fetch_list_text(source, timeout=timeout))
                if not domains:
                    raise UnsafeListError(
                        "the list contained no usable domains",
                        "That blocklist had no usable entries, so it was ignored.",
                    )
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
            failed = any(result.status != "ok" for result in results)
            if failed:
                # A source that failed this time must not silently lose the
                # domains it contributed before, so keep the previous list too.
                with self._lock:
                    merged |= self._domains
            elif not force and too_small_to_swap(self.count, len(merged)):
                note = (
                    f"new list has {len(merged):,} domains, far fewer than the "
                    f"{self.count:,} we already have"
                )
                logger.warning("Blocklist update refused: %s", note)
                return [
                    UpdateResult(
                        r.source, 0, "error", note,
                        "The new list looked far smaller than the current one, so we kept "
                        "the current one.",
                    )
                    for r in results
                ]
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
