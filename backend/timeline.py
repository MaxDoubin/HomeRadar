"""Household activity timeline, weekly "what changed" summary and impact numbers.

Group C: family. The timeline merges several indexed sources into one feed that a
parent can read:

* ``events`` (new devices, approvals/blocks, resolved alerts, protection changes,
  pauses and bedtimes recorded by other tracks, anything else via ``record_event``)
* ``alerts`` (alerts raised)
* ``traffic_logs`` with ``block_category = 'threat'`` -- one item per device per hour,
  never one per lookup, so a noisy device cannot flood the feed
* ``trust_scores`` (notable score changes only)

Ordering and cursors
--------------------
Items sort by ``(ts, source rank, numeric id)`` descending. ``ts`` is the stored ISO
string, compared as text (all writers use UTC ``isoformat``). A cursor is the opaque
string ``"<ts>~<rank>~<id>"`` of the last item served; every source is queried with a
keyset condition, so pages never repeat or skip items even when timestamps tie. Every
query has a LIMIT of ``limit + 1``.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.db import lifetime
from backend.db.blockstats import SIMULATED_REASONS
from backend.dns import categories
from backend.insights.naming import identities
from backend.monitor import lan_access

MAX_LIMIT = 200
DEFAULT_LIMIT = 50
SCORE_CHANGE_MIN = 5  # smaller trust-score wobbles are not "notable"

# group -> kinds (group names are accepted by the ``kind`` filter too)
KIND_GROUPS = {
    "devices": ("new_device",),
    "access": ("approval", "block", "pending"),
    "alerts": ("alert_raised", "alert_resolved"),
    "protection": ("protection_change",),
    "pauses": ("pause",),
    "threats": ("threat_blocked",),
    "scores": ("score_change",),
    "other": ("activity",),
}
ALL_KINDS = tuple(kind for kinds in KIND_GROUPS.values() for kind in kinds)

# Source ranks: tie-break order inside one timestamp (higher sorts first).
_RANK = {"event": 3, "alert": 2, "score": 1, "threat": 0}

_NOISE_EVENTS = ("ip_changed", "type_changed", "reconnected", "alert_raised")

_EVENT_KIND_SQL = """CASE
    WHEN e.event_type = 'new_device' THEN 'new_device'
    WHEN e.event_type = 'authorization_changed' THEN
        CASE e.detail WHEN 'authorized' THEN 'approval' WHEN 'blocked' THEN 'block' ELSE 'pending' END
    WHEN e.event_type = 'alert_resolved' THEN 'alert_resolved'
    WHEN e.event_type LIKE 'protection%' OR e.event_type = 'setting_changed' THEN 'protection_change'
    WHEN e.event_type LIKE '%paused' OR e.event_type LIKE '%resumed'
         OR e.event_type LIKE 'bedtime%' OR e.event_type LIKE 'pause%' THEN 'pause'
    ELSE 'activity' END"""


def _utc_iso(value: str | datetime | None) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        text = value
        try:
            return _utc_iso(datetime.fromisoformat(text.replace("Z", "+00:00")))
        except (ValueError, OverflowError) as exc:
            # Overflow: a date at the edge of the calendar that UTC would push past it.
            raise ValueError(f"not a valid date/time: {text[:40]!r}") from exc
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _expand_kinds(kind: str | None) -> set[str] | None:
    if not kind:
        return None
    wanted: set[str] = set()
    for part in kind.split(","):
        part = part.strip()
        if not part:
            continue
        if part in KIND_GROUPS:
            wanted.update(KIND_GROUPS[part])
        elif part in ALL_KINDS:
            wanted.add(part)
        else:
            raise ValueError(f"unknown kind: {part!r}")
    return wanted or None


def encode_cursor(ts: str, rank: int, row_id: int) -> str:
    return f"{ts}~{rank}~{row_id}"


def decode_cursor(cursor: str) -> tuple[str, int, int]:
    try:
        ts, rank, row_id = cursor.rsplit("~", 2)
        return ts, int(rank), int(row_id)
    except ValueError as exc:
        raise ValueError("invalid cursor") from exc


def _has_person_column(conn) -> bool:
    return any(r[1] == "person_id" for r in conn.execute("PRAGMA table_info(devices)").fetchall())


def _keyset(ts_col: str, id_col: str, rank: int, cursor: tuple[str, int, int] | None, direction: str):
    """SQL fragment (starting with " AND") + params for rows strictly past ``cursor``.

    ``direction`` is "before" (older than the cursor) or "after" (newer).
    """
    if cursor is None:
        return "", []
    c_ts, c_rank, c_id = cursor
    older = direction == "before"
    op = "<" if older else ">"
    if rank == c_rank:
        return (
            f" AND ({ts_col} {op} ? OR ({ts_col} = ? AND {id_col} {op} ?))",
            [c_ts, c_ts, c_id],
        )
    # On equal timestamps a lower-ranked source sorts after (is older than) the cursor.
    include_tie = (rank < c_rank) if older else (rank > c_rank)
    return (f" AND {ts_col} {op}{'=' if include_tie else ''} ?", [c_ts])


def _range(ts_col: str, since: str | None, until: str | None):
    sql, params = "", []
    if since:
        sql += f" AND {ts_col} >= ?"
        params.append(since)
    if until:
        sql += f" AND {ts_col} <= ?"
        params.append(until)
    return sql, params


def _meta(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _who(device: dict | None) -> str:
    return _name_of(device) or "A device"


def _name_of(device: dict | None) -> str | None:
    return device["display_name"] if device else None


def _humanize(event_type: str) -> str:
    return event_type.replace("_", " ").capitalize()


def _item(item_id, ts, kind, severity, title, detail, device_id, device, meta) -> dict[str, Any]:
    return {
        "id": item_id,
        "ts": ts,
        "kind": kind,
        "severity": severity,
        "title": title,
        "detail": detail,
        "device_id": device_id,
        "device_name": _name_of(device),
        "device": device,  # how the name in the sentences came about: see naming.identities()
        "meta": meta,
    }


# How long a pause lasts, by the code the pause button sends (family.DURATIONS).
PAUSE_WORDS = {
    "15m": "for 15 minutes",
    "1h": "for 1 hour",
    "tomorrow": "until tomorrow",
    "until_resumed": "until someone turns it back on",
}
# Notes as earlier versions stored them, codes and all.
_OLD_PAUSE = re.compile(r"^Paused internet for (.+) \((\w+)\)$", re.S)
_OLD_ALLOWED = re.compile(r"^(\S+) is now (for a while|always) allowed for (.+)$", re.S)


def _reworded(note: str) -> str:
    """An older stored note in today's words, so nobody reads "(until_resumed)"."""
    if (match := _OLD_PAUSE.match(note)) and match[2] in PAUSE_WORDS:
        return f"Paused internet for {match[1]} {PAUSE_WORDS[match[2]]}"
    if match := _OLD_ALLOWED.match(note):
        how = "always allowed" if match[2] == "always" else "allowed for a while"
        where = "for the whole household" if match[3] == "the whole household" else f"on {match[3]}"
        return f"{match[1]} is now {how} {where}"
    return note


def _device_note(event_type: str, who: str, raw: str, meta: dict[str, Any]) -> tuple[str, str] | None:
    """(title, detail) for events that store only a short note ("ended early", or a bare name)."""
    if event_type == "device_paused":
        how_long = PAUSE_WORDS.get(str(meta.get("duration")), "for a while")
        title = f"Paused the internet on {who} {how_long}"
        return title, title
    if event_type == "device_resumed":
        title = f"Turned the internet back on for {who}"
        return title, title
    if event_type == "renamed":
        title = (f"{who} went back to its automatic name" if raw == "reverted to automatic name"
                 else f"A device is now called \"{raw}\"")
        return title, title
    if event_type == "device_quarantined":
        return f"{who} is waiting for approval", "It has not been approved yet."
    if event_type == "device_approved":
        title = f"{who} no longer has to wait for approval"
        return title, title
    if event_type == "guest_pass_started":
        hours = raw.split(" ", 1)[0]
        title = f"{who} got a guest pass for {hours} {'hour' if hours == '1' else 'hours'}"
        return title, "It can use the internet until the pass runs out."
    if event_type == "guest_pass_expired":
        title = f"{who}'s guest pass was ended early" if raw == "ended early" else f"{who}'s guest pass ran out"
        return title, "It is waiting for your approval again."
    return None


def _devices(conn, rows) -> dict[int, dict]:
    """The devices behind ``rows``, named as the Devices page names them."""
    return identities(conn, (row["device_id"] for row in rows))


def _event_item(row, device: dict | None) -> dict[str, Any]:
    kind = row["kind"]
    who = _who(device)
    raw = _reworded(row["detail"] or "")
    meta = _meta(row["meta"])
    severity = "info"
    if kind == "new_device":
        title = f"{who} joined your network"
        detail = "A new device showed up. Check that you recognize it."
        severity = "notice"
    elif kind == "approval":
        title, detail = f"{who} was approved", "You said this device is allowed on your network."
    elif kind == "block":
        title, detail = (
            f"{who} was blocked",
            "Websites and most apps stop working on it while it uses Home Radar.",
        )
        severity = "notice"
    elif kind == "pending":
        title, detail = f"{who} is waiting for approval", "It has not been approved yet."
        severity = "notice"
    elif kind == "alert_resolved":
        title = "An alert was marked as handled"
        detail = f"\"{raw}\" was resolved." if raw else "An alert was resolved."
    elif kind == "protection_change":
        title = "A protection setting changed"
        detail = raw or "A protection setting was changed."
        severity = "notice"
    elif raw == lan_access.BEGAN and lan_access.held_back():
        title, detail = raw, lan_access.HOW_TO_END_IT  # only while there is something to fix
    elif raw and (note := _device_note(row["event_type"], who, raw, meta)):
        title, detail = note
    else:  # pause and anything another track records
        title = detail = raw or _humanize(row["event_type"])
    return _item(
        f"event:{row['id']}", row["ts"], kind, severity, title, detail,
        row["device_id"], device, {**meta, "event_type": row["event_type"]},
    )


def _fetch_events(conn, kinds, device_id, person_id, has_person, cursor, direction, since, until, n):
    ks, kp = _keyset("e.created_at", "e.id", _RANK["event"], cursor, direction)
    rs, rp = _range("e.created_at", since, until)
    sql = (
        f"SELECT e.id, e.created_at AS ts, e.event_type, e.detail, e.meta, e.device_id, "  # nosec B608: fixed fragments only
        f"{_EVENT_KIND_SQL} AS kind "
        "FROM events e LEFT JOIN devices d ON d.id = e.device_id "
        f"WHERE e.event_type NOT IN ({','.join('?' * len(_NOISE_EVENTS))})"
    )
    params: list[Any] = list(_NOISE_EVENTS)
    if kinds is not None:
        sql += f" AND {_EVENT_KIND_SQL} IN ({','.join('?' * len(kinds))})"
        params += sorted(kinds)
    if device_id is not None:
        sql += " AND e.device_id = ?"
        params.append(device_id)
    if person_id is not None:
        meta_match = "json_extract(CASE WHEN json_valid(e.meta) THEN e.meta END, '$.person_id') = ?"
        if has_person:
            # Person-level events (e.g. a pause) carry the person in meta, not a device.
            sql += f" AND (d.person_id = ? OR {meta_match})"
            params.append(person_id)
        else:
            sql += f" AND {meta_match}"
        params.append(person_id)
    sql += ks + rs
    params += kp + rp
    order = "DESC" if direction == "before" else "ASC"
    sql += f" ORDER BY e.created_at {order}, e.id {order} LIMIT ?"
    params.append(n)
    rows = conn.execute(sql, params).fetchall()
    devices = _devices(conn, rows)
    return [_event_item(r, devices.get(r["device_id"])) for r in rows]


def _fetch_alerts(conn, device_id, person_id, has_person, cursor, direction, since, until, n):
    if person_id is not None and not has_person:
        return []
    ks, kp = _keyset("a.created_at", "a.id", _RANK["alert"], cursor, direction)
    rs, rp = _range("a.created_at", since, until)
    sql = (
        "SELECT a.id, a.created_at AS ts, a.severity, a.title, a.description, a.device_id, "  # nosec B608: fixed fragments only
        "a.is_resolved "
        "FROM alerts a LEFT JOIN devices d ON d.id = a.device_id WHERE 1 = 1"
    )
    params: list[Any] = []
    if device_id is not None:
        sql += " AND a.device_id = ?"
        params.append(device_id)
    if person_id is not None:
        sql += " AND d.person_id = ?"
        params.append(person_id)
    sql += ks + rs
    params += kp + rp
    order = "DESC" if direction == "before" else "ASC"
    sql += f" ORDER BY a.created_at {order}, a.id {order} LIMIT ?"
    params.append(n)
    items = []
    rows = conn.execute(sql, params).fetchall()
    devices = _devices(conn, rows)
    for r in rows:
        device = devices.get(r["device_id"])
        severity = "warning" if r["severity"] in ("warning", "critical") else "info"
        items.append(_item(
            f"alert:{r['id']}", r["ts"], "alert_raised", severity,
            f"New alert: {r['title']}", r["description"] or r["title"],
            r["device_id"], device,
            {"alert_id": r["id"], "alert_severity": r["severity"], "resolved": bool(r["is_resolved"])},
        ))
    return items


_REASON = re.compile(r"^(?:Network exposure: (?=\D))?(.+): ([+-]\d+)$", re.S)


def _score_reasons(stored: str) -> list[str]:
    """"Network exposure: telnet exposed: -5; Open security alert: -10" in plain words."""
    out = []
    for part in filter(None, stored.split("; ")):
        if match := _REASON.match(part):
            # Earlier versions lowercased the first letter of "RTSP" and "SMB" too.
            label = re.sub(r"^[a-z](?=[A-Z]{2})", lambda first: first[0].upper(), match[1])
            points = abs(int(match[2]))
            part = f"{label[:1].upper()}{label[1:]} ({_plural(points, 'point')} off)"
        out.append(part)
    return out


def _fetch_scores(conn, device_id, person_id, has_person, cursor, direction, since, until, n):
    if person_id is not None and not has_person:
        return []
    ks, kp = _keyset("t.created_at", "t.id", _RANK["score"], cursor, direction)
    rs, rp = _range("t.created_at", since, until)
    inner = (
        "SELECT t.id, t.created_at, t.score, t.reason, t.device_id, "  # nosec B608: fixed fragments only
        "(SELECT p.score FROM trust_scores p WHERE p.device_id = t.device_id AND p.id < t.id "
        " ORDER BY p.id DESC LIMIT 1) AS prev_score "
        f"FROM trust_scores t WHERE 1 = 1{ks}{rs}"
    )
    params: list[Any] = kp + rp
    if device_id is not None:
        inner += " AND t.device_id = ?"
        params.append(device_id)
    order = "DESC" if direction == "before" else "ASC"
    sql = (
        "SELECT x.id, x.created_at AS ts, x.score, x.prev_score, x.reason, x.device_id "  # nosec B608: fixed fragments only
        f"FROM ({inner}) x LEFT JOIN devices d ON d.id = x.device_id "
        f"WHERE x.prev_score IS NOT NULL AND ABS(x.score - x.prev_score) >= {SCORE_CHANGE_MIN}"
    )
    if person_id is not None:
        sql += " AND d.person_id = ?"
        params.append(person_id)
    sql += f" ORDER BY x.created_at {order}, x.id {order} LIMIT ?"
    params.append(n)
    items = []
    rows = conn.execute(sql, params).fetchall()
    devices = _devices(conn, rows)
    for r in rows:
        device = devices.get(r["device_id"])
        who = _who(device)
        delta = r["score"] - r["prev_score"]
        went = "improved" if delta > 0 else "dropped"
        severity = "notice" if delta <= -15 else "info"
        detail = f"It {went} from {r['prev_score']} to {r['score']}."
        if reasons := _score_reasons(r["reason"] or ""):
            # What is stored with a score is everything that lowers it now, so after a
            # rise it is what is left to fix, not the reason the score went up.
            lead = "Still lowering it" if delta > 0 else "Reason" if len(reasons) == 1 else "Reasons"
            detail += f" {lead}: {'; '.join(reasons)}."
        items.append(_item(
            f"score:{r['id']}", r["ts"], "score_change", severity,
            f"{who}'s trust score {went} to {r['score']}", detail,
            r["device_id"], device,
            {"old_score": r["prev_score"], "new_score": r["score"], "reason": r["reason"]},
        ))
    return items


def _hour_start(ts: str) -> str:
    return ts[:13] + ":00:00+00:00"


def _hour_end(ts: str) -> str:
    try:
        parsed = datetime.fromisoformat(_hour_start(ts))
    except ValueError:
        return ts
    return (parsed + timedelta(hours=1)).isoformat()


def _fetch_threats(conn, device_id, person_id, has_person, cursor, direction, since, until, n):
    """One item per (device, hour). id = smallest traffic row id in the group."""
    if person_id is not None and not has_person:
        return []
    params: list[Any] = [*SIMULATED_REASONS, categories.THREAT]
    sql = (
        "SELECT substr(t.created_at, 1, 13) || ':00:00+00:00' AS ts, MIN(t.id) AS gid, "  # nosec B608: fixed fragments only
        "t.device_id AS device_id, COUNT(*) AS n, COUNT(DISTINCT t.domain) AS domains, "
        "MIN(t.domain) AS example, "
        f"MIN(COALESCE(t.threat_reason, '') IN ({','.join('?' * len(SIMULATED_REASONS))})) AS simulated "
        "FROM traffic_logs t LEFT JOIN devices d ON d.id = t.device_id "
        "WHERE t.block_category = ?"
    )
    # Coarse range on the indexed raw column; the exact keyset is applied in HAVING.
    if since:
        sql += " AND t.created_at >= ?"
        params.append(_hour_start(since))
    if until:
        sql += " AND t.created_at <= ?"
        params.append(until)
    if cursor is not None:
        if direction == "before":
            sql += " AND t.created_at < ?"
            params.append(_hour_end(cursor[0]))
        else:
            sql += " AND t.created_at >= ?"
            params.append(_hour_start(cursor[0]))
    if device_id is not None:
        sql += " AND t.device_id = ?"
        params.append(device_id)
    if person_id is not None:
        sql += " AND d.person_id = ?"
        params.append(person_id)
    sql += " GROUP BY ts, t.device_id"
    ks, kp = _keyset("ts", "gid", _RANK["threat"], cursor, direction)
    if ks:
        sql += " HAVING " + ks[len(" AND "):]
        params += kp
    order = "DESC" if direction == "before" else "ASC"
    sql += f" ORDER BY ts {order}, gid {order} LIMIT ?"
    params.append(n)
    items = []
    rows = conn.execute(sql, params).fetchall()
    devices = _devices(conn, rows)
    for r in rows:
        device = devices.get(r["device_id"])
        who = _who(device)
        count = r["n"]
        detail = (
            f"{who} tried to reach a known-bad website "
            f"{count} time{'s' if count != 1 else ''} this hour."
        )
        if r["example"]:
            detail += f" Example: {r['example']}."
        items.append(_item(
            f"threat:{r['gid']}", r["ts"], "threat_blocked", "warning",
            f"Stopped {_dangerous_lookups(count)}" + (f" from {who}" if device else ""),
            detail + " It was blocked before it could cause harm.",
            r["device_id"], device,
            {"blocked": count, "distinct_domains": r["domains"], "example_domain": r["example"],
             **({"simulated": True} if r["simulated"] else {})},
        ))
    return items


def _sort_key(item: dict[str, Any]) -> tuple[str, int, int]:
    source, _, num = item["id"].partition(":")
    return (item["ts"], _RANK[source], int(num))


def get_timeline(
    conn,
    *,
    limit: int = DEFAULT_LIMIT,
    before: str | None = None,
    after: str | None = None,
    kind: str | None = None,
    device_id: int | None = None,
    person_id: int | None = None,
    since: str | datetime | None = None,
    until: str | datetime | None = None,
) -> dict[str, Any]:
    """Return one page of the feed, newest first.

    ``before``/``after`` are opaque cursors from ``next_cursor``/``prev_cursor``;
    pass at most one. Raises ValueError on a bad cursor, kind or date.
    """
    if before and after:
        raise ValueError("pass either before or after, not both")
    limit = max(1, min(int(limit), MAX_LIMIT))
    kinds = _expand_kinds(kind)
    since_s, until_s = _utc_iso(since), _utc_iso(until)
    direction = "after" if after else "before"
    raw_cursor = after or before
    cursor = decode_cursor(raw_cursor) if raw_cursor else None
    has_person = _has_person_column(conn)

    def wanted(source_kind: str) -> bool:
        return kinds is None or source_kind in kinds

    args = (device_id, person_id, has_person, cursor, direction, since_s, until_s, limit + 1)
    items: list[dict[str, Any]] = []
    if kinds is None:
        event_kinds = None
    else:
        event_kinds = kinds - {"alert_raised", "threat_blocked", "score_change"}
    if event_kinds is None or event_kinds:
        items += _fetch_events(conn, event_kinds, *args)
    if wanted("alert_raised"):
        items += _fetch_alerts(conn, *args)
    if wanted("score_change"):
        items += _fetch_scores(conn, *args)
    if wanted("threat_blocked"):
        items += _fetch_threats(conn, *args)

    items.sort(key=_sort_key, reverse=(direction == "before"))
    page = items[:limit]
    has_more = len(items) > limit
    if direction == "after":
        page.reverse()  # always return newest first
    out: dict[str, Any] = {
        "items": page,
        "limit": limit,
        "next_cursor": None,
        "prev_cursor": None,
        "has_more": has_more,
    }
    if page:
        newest, oldest = page[0], page[-1]
        if direction == "before":
            if has_more:
                out["next_cursor"] = encode_cursor(*_sort_key(oldest))
            if cursor is not None:
                out["prev_cursor"] = encode_cursor(*_sort_key(newest))
        else:
            if has_more:
                out["prev_cursor"] = encode_cursor(*_sort_key(newest))
            out["next_cursor"] = encode_cursor(*_sort_key(oldest))
    return out


# ---------------------------------------------------------------------------
# Weekly summary
# ---------------------------------------------------------------------------

_COUNT_KEYS = (
    "new_devices", "approvals", "blocks", "alerts_raised", "alerts_resolved",
    "threats_stopped", "trackers_blocked", "protection_changes", "pauses", "score_changes",
)


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _dangerous_lookups(n: int) -> str:
    """What was really stopped: the lookup of a name, before any connection was made."""
    return (
        "1 lookup of a dangerous website"
        if n == 1
        else f"{_plural(n, 'lookup')} of dangerous websites"
    )


def weekly_summary(conn, now: datetime | None = None) -> dict[str, Any]:
    """What changed in the 7 days before ``now`` (default: the current time).

    The period is the half-open interval ``[now - 7 days, now)``: something that
    happened exactly at ``start`` counts, something exactly at ``end`` does not.
    Returns ``{"period": {"start", "end"}, "counts": {...}, "highlights": [<=5 str],
    "headline": str, "devices": [...]}``. Cost: one grouped query per source, all index-range scans.
    """
    end_dt = now or datetime.now(timezone.utc)
    if end_dt.tzinfo is None:
        end_dt = end_dt.replace(tzinfo=timezone.utc)
    end_dt = end_dt.astimezone(timezone.utc)
    start, end = (end_dt - timedelta(days=7)).isoformat(), end_dt.isoformat()
    counts = dict.fromkeys(_COUNT_KEYS, 0)

    for r in conn.execute(
        f"""SELECT {_EVENT_KIND_SQL} AS kind, e.event_type AS event_type, COUNT(*) AS n,
                   COUNT(DISTINCT COALESCE(e.device_id, -e.id)) AS devices
            FROM events e WHERE e.created_at >= ? AND e.created_at < ?
            AND e.event_type NOT IN ({','.join('?' * len(_NOISE_EVENTS))})
            GROUP BY kind, e.event_type""",  # nosec B608
        [start, end, *_NOISE_EVENTS],
    ).fetchall():
        kind, n = r["kind"], r["n"]
        # "2 new devices" means two devices, not one that was removed and came back.
        if kind == "new_device":
            counts["new_devices"] += r["devices"]
        elif kind == "approval":
            counts["approvals"] += r["devices"]
        elif kind == "block":
            counts["blocks"] += r["devices"]
        elif kind == "alert_resolved":
            counts["alerts_resolved"] += n
        elif kind == "protection_change":
            counts["protection_changes"] += n
        elif kind == "pause" and not r["event_type"].endswith(("resumed", "ended")):
            counts["pauses"] += n

    counts["alerts_raised"] = conn.execute(
        "SELECT COUNT(*) FROM alerts WHERE created_at >= ? AND created_at < ?", (start, end)
    ).fetchone()[0]
    for r in conn.execute(
        """SELECT block_category, COUNT(*) AS n FROM traffic_logs
           WHERE block_category IN (?, ?) AND created_at >= ? AND created_at < ?
           GROUP BY block_category""",
        (categories.THREAT, categories.ADS_TRACKERS, start, end),
    ).fetchall():
        key = "threats_stopped" if r["block_category"] == categories.THREAT else "trackers_blocked"
        counts[key] = r["n"]
    counts["score_changes"] = conn.execute(
        f"""SELECT COUNT(*) FROM (
                SELECT t.score AS score, (SELECT p.score FROM trust_scores p
                                 WHERE p.device_id = t.device_id AND p.id < t.id
                                 ORDER BY p.id DESC LIMIT 1) AS prev
                FROM trust_scores t WHERE t.created_at >= ? AND t.created_at < ?)
            WHERE prev IS NOT NULL AND ABS(score - prev) >= {SCORE_CHANGE_MIN}""",  # nosec B608
        (start, end),
    ).fetchone()[0]

    highlights, devices = _highlights(conn, counts, start, end)
    return {
        "period": {"start": start, "end": end},
        "counts": counts,
        "highlights": highlights,
        "headline": _headline(counts),
        "devices": devices,  # those the highlights name: see naming.identities()
    }


def _headline(c: dict[str, int]) -> str:
    if c["threats_stopped"]:
        text = f"{_dangerous_lookups(c['threats_stopped'])} stopped this week"
        if c["new_devices"]:
            text += f", and {_plural(c['new_devices'], 'new device')} joined"
        return text + "."
    parts = []
    if c["new_devices"]:
        parts.append(f"{_plural(c['new_devices'], 'new device')} joined")
    if c["alerts_raised"]:
        parts.append(f"{_plural(c['alerts_raised'], 'alert')} raised")
    if parts:
        return "This week: " + " and ".join(parts) + "."
    return "A quiet week: nothing needed your attention."


def _listed(names: list[str], total: int) -> str:
    """"Den TV, Espressif smart device \u00d72, and 9 more"."""
    text = ", ".join(name if times == 1 else f"{name} \u00d7{times}" for name, times in Counter(names).items())
    return text + (f", and {total - len(names)} more" if total > len(names) else "")


def _highlights(conn, c: dict[str, int], start: str, end: str) -> tuple[list[str], list[dict]]:
    """(sentences, the devices they name)."""
    out: list[str] = []
    named: list[dict] = []
    if c["threats_stopped"]:
        top = conn.execute(
            """SELECT device_id, COUNT(*) AS n FROM traffic_logs
               WHERE block_category = ? AND created_at >= ? AND created_at < ?
               GROUP BY device_id ORDER BY n DESC LIMIT 1""",
            (categories.THREAT, start, end),
        ).fetchone()
        line = f"Home Radar stopped {_dangerous_lookups(c['threats_stopped'])}."
        device = _devices(conn, [top]).get(top["device_id"]) if top else None
        if device and c["threats_stopped"] / 2 < top["n"] < c["threats_stopped"]:
            named.append(device)
            line += f" Most came from {device['display_name']}."
        out.append(line)
    if c["new_devices"]:
        joined = conn.execute(
            """SELECT device_id FROM events
               WHERE event_type = 'new_device' AND created_at >= ? AND created_at < ?
                 AND device_id IS NOT NULL
               GROUP BY device_id ORDER BY MAX(created_at) DESC, MAX(id) DESC LIMIT 3""",
            (start, end),
        ).fetchall()
        by_id = _devices(conn, joined)
        arrived = [by_id[row["device_id"]] for row in joined if row["device_id"] in by_id]
        named += arrived
        names = [device["display_name"] for device in arrived]
        line = f"{_plural(c['new_devices'], 'new device')} joined your network"
        out.append(line + (f": {_listed(names, c['new_devices'])}." if names else "."))
    if c["blocks"]:
        out.append(f"You blocked {_plural(c['blocks'], 'device')}.")
    if c["alerts_raised"]:
        open_now = conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE is_resolved = 0 AND created_at >= ? AND created_at < ?",
            (start, end),
        ).fetchone()[0]
        line = f"{_plural(c['alerts_raised'], 'alert')} raised"
        out.append(line + (f", {open_now} still open." if open_now else ", all handled."))
    if c["protection_changes"]:
        out.append(f"Protection settings were changed {_plural(c['protection_changes'], 'time')}.")
    if c["pauses"]:
        out.append(f"Internet was paused {_plural(c['pauses'], 'time')}.")
    if c["score_changes"]:
        out.append(f"{_plural(c['score_changes'], 'change')} in device trust scores worth a look.")
    if c["trackers_blocked"]:
        out.append("1 ad or tracking request was blocked." if c["trackers_blocked"] == 1
                   else f"{c['trackers_blocked']:,} ad and tracking requests were blocked.")
    return out[:5], named


def render_weekly_summary_text(summary: dict[str, Any]) -> str:
    """Plain-text rendering of :func:`weekly_summary` for emails and chat."""
    c = summary["counts"]
    period = summary["period"]
    lines = [
        summary["headline"],
        f"({period['start'][:10]} to {period['end'][:10]})",
        "",
    ]
    if summary["highlights"]:
        lines.append("Highlights")
        lines += [f"  - {' '.join(h.split())}" for h in summary["highlights"]]  # names stay on one line
        lines.append("")
    lines += [
        "The week in numbers",
        f"  New devices:          {c['new_devices']}",
        f"  Devices approved:     {c['approvals']}",
        f"  Devices blocked:      {c['blocks']}",
        f"  Alerts raised:        {c['alerts_raised']}",
        f"  Alerts resolved:      {c['alerts_resolved']}",
        f"  Threats stopped:      {c['threats_stopped']}",
        f"  Trackers blocked:     {c['trackers_blocked']}",
        f"  Protection changes:   {c['protection_changes']}",
        f"  Pauses:               {c['pauses']}",
        f"  Trust score changes:  {c['score_changes']}",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Lifetime impact
# ---------------------------------------------------------------------------


def impact_summary(conn, now: datetime | None = None) -> dict[str, Any]:
    """What Home Radar has done since the start, past the point where old lookups are
    cleared out (see ``backend.db.lifetime``).

    ``days_protected``: whole days from the earliest sign Home Radar was running
    (oldest of: first device seen, first activity event, first DNS lookup, setup
    completion) until now; 0 when nothing has happened yet, otherwise at least 1.
    """
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)

    total = lifetime.totals(conn)
    threats, trackers, first = total["threats"], total["trackers"], total["first_at"]
    devices = conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
    days = 0 if first is None else max(1, (now_dt - first).days)

    return {
        "threats_stopped": {
            "value": threats,
            "label": f"{_dangerous_lookups(threats)} stopped before anything was loaded",
        },
        "trackers_blocked": {
            "value": trackers,
            "label": f"{_plural(trackers, 'ad and tracking request')} blocked to protect your privacy",
        },
        "other_blocked": {
            "value": total["other_blocked"],
            "label": f"{_plural(total['other_blocked'], 'request')} blocked for other reasons, such as bedtime or a way around protection",
        },
        "lookups_checked": {
            "value": total["lookups"],
            "label": f"{_plural(total['lookups'], 'website lookup')} checked",
        },
        "devices_protected": {
            "value": devices,
            "label": f"{_plural(devices, 'device')} watched over on your network",
        },
        "days_protected": {
            "value": days,
            "label": f"Protecting your home for {_plural(days, 'day')}",
        },
        "since": first.isoformat() if first else None,
    }
