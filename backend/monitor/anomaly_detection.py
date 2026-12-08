"""Small-data volume anomaly detection against a device's own hourly baseline.

The detector samples one *completed clock hour* per hour (so samples never
overlap), needs two days of samples before it speaks, only alerts when the
change is large in absolute terms as well as statistically, and never lets a
flagged hour teach the baseline that it is normal. The hour-of-day habit model
in ``habits`` is the primary detector; this one catches plain volume jumps.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from backend.db import models
from backend.monitor import habits

MIN_SAMPLES = 48  # two days of hourly samples
Z_THRESHOLD = 3.0
RATIO_THRESHOLD = 5.0  # must also be at least this many times the usual level
SD_FLOOR_FRACTION = 0.25  # standard deviation is never taken below 25% of the mean
# Smallest absolute rise over the usual level worth telling a household about.
MIN_ABSOLUTE_DELTA = {"queries": 20.0, "unique_domains": 10.0, "bytes": 5_000_000.0}
_DEFAULT_MIN_DELTA = 20.0

_METRIC_TEXT = {
    "queries": ("Busier than usual online", "internet lookups"),
    "unique_domains": ("Contacting more websites than usual", "different websites"),
    "bytes": ("Sending more data than usual", "bytes of traffic"),
}


@dataclass(frozen=True)
class Anomaly:
    metric: str
    value: float
    expected: float
    z_score: float


def observe_metric(
    conn, device_id: int, metric: str, value: float, now: datetime | None = None
) -> Anomaly | None:
    """Compare one hourly sample to the device's baseline, then learn from it
    unless it was flagged. Callers sample at most once per clock hour."""
    row = conn.execute(
        "SELECT * FROM behavior_baselines WHERE device_id = ? AND metric = ?",
        (device_id, metric),
    ).fetchone()
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    if row is None:
        conn.execute(
            """INSERT INTO behavior_baselines
               (device_id, metric, mean, variance, samples, updated_at)
               VALUES (?, ?, ?, 0, 1, ?)""",
            (device_id, metric, value, stamp),
        )
        return None

    samples = int(row["samples"])
    mean = float(row["mean"])
    m2 = float(row["variance"])
    standard_deviation = math.sqrt(m2 / max(1, samples - 1)) if samples > 1 else 0.0
    standard_deviation = max(standard_deviation, SD_FLOOR_FRACTION * mean, 1.0)
    z_score = (value - mean) / standard_deviation
    min_delta = MIN_ABSOLUTE_DELTA.get(metric, _DEFAULT_MIN_DELTA)
    anomaly = (
        Anomaly(metric, value, mean, round(z_score, 2))
        if samples >= MIN_SAMPLES
        and value - mean >= min_delta
        and value >= RATIO_THRESHOLD * max(mean, 1.0)
        and z_score >= Z_THRESHOLD
        else None
    )

    if anomaly is not None:
        # Keep the unusual hour out of the baseline, but mark it as sampled so
        # the same hour isn't re-evaluated (and re-alerted) every cycle.
        conn.execute(
            "UPDATE behavior_baselines SET updated_at = ? WHERE device_id = ? AND metric = ?",
            (stamp, device_id, metric),
        )
        return anomaly
    new_samples = samples + 1
    delta = value - mean
    new_mean = mean + delta / new_samples
    new_m2 = m2 + delta * (value - new_mean)
    conn.execute(
        """UPDATE behavior_baselines SET mean = ?, variance = ?, samples = ?, updated_at = ?
           WHERE device_id = ? AND metric = ?""",
        (new_mean, new_m2, new_samples, stamp, device_id, metric),
    )
    return anomaly


def _sampled_this_hour(conn, device_id: int, hour_start: datetime) -> bool:
    row = conn.execute(
        "SELECT MAX(updated_at) AS hour FROM behavior_baselines WHERE device_id = ?",
        (device_id,),
    ).fetchone()
    if not row or not row["hour"]:
        return False
    try:
        last = datetime.fromisoformat(row["hour"])
    except ValueError:
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return habits.floor_hour(last) >= hour_start + timedelta(hours=1)


def _describe(anomaly: Anomaly) -> str:
    noun = _METRIC_TEXT.get(anomaly.metric, (anomaly.metric, anomaly.metric))[1]
    usual = max(anomaly.expected, 1.0)
    return (
        f"In the last hour this device recorded {anomaly.value:g} {noun}, about "
        f"{anomaly.value / usual:.0f} times its usual {anomaly.expected:.0f}. "
        "If you just switched it on or started using it, this is normal."
    )


def analyze_device(conn, device_id: int, now: datetime | None = None) -> list[Anomaly]:
    habits.analyze_device_habits(conn, device_id, now)

    now = now or datetime.now(timezone.utc)
    window_end = habits.floor_hour(now)
    window_start = window_end - timedelta(hours=1)
    if _sampled_this_hour(conn, device_id, window_start):
        return []  # one non-overlapping sample per clock hour
    current = conn.execute(
        """SELECT COUNT(CASE WHEN domain IS NOT NULL AND domain != '' THEN 1 END) AS queries,
                  COUNT(DISTINCT NULLIF(domain, '')) AS unique_domains,
                  COALESCE(SUM(CASE WHEN domain IS NULL AND dest_ip IS NOT NULL
                                    THEN bytes_sent + bytes_received END), 0) AS bytes
           FROM traffic_logs
           WHERE device_id = ?
             AND julianday(created_at) >= julianday(?) AND julianday(created_at) < julianday(?)""",
        (device_id, window_start.isoformat(), window_end.isoformat()),
    ).fetchone()

    anomalies = []
    for metric in ("queries", "unique_domains", "bytes"):
        anomaly = observe_metric(conn, device_id, metric, float(current[metric]), now)
        if anomaly:
            anomalies.append(anomaly)
            title, _ = _METRIC_TEXT[metric]
            models.create_alert_once(
                conn,
                device_id,
                "warning",
                title,
                _describe(anomaly),
                alert_key=f"volume:{metric}",
            )
    return anomalies
