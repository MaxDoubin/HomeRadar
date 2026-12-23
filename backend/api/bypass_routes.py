"""Bypass protection settings: canaries, public encrypted DNS blocking and detection."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend import services
from backend.api.deps import require_token
from backend.db import get_conn, models
from backend.dns import bypass
from backend.insights.naming import identity_fields

router = APIRouter(tags=["DNS protection"])

def _devices_detected(conn) -> list[dict]:
    clauses, params = [], []
    for name in bypass.PUBLIC_RESOLVERS:
        clauses.append("t.domain = ? OR t.domain LIKE ?")
        params += [name, f"%.{name}"]
    rows = conn.execute(
        f"""SELECT t.device_id,
                   MAX(t.created_at) AS last_seen, t.domain
            FROM traffic_logs t JOIN devices d ON d.id = t.device_id
            WHERE julianday(t.created_at) >= julianday('now', '-7 days')
              AND ({' OR '.join(clauses)})
            GROUP BY t.device_id
            ORDER BY last_seen DESC""",  # nosec B608 - clauses are fixed text, values bound
        params,
    ).fetchall()
    found = []
    for r in rows:
        device = conn.execute("SELECT * FROM devices WHERE id = ?", (r["device_id"],)).fetchone()
        named = identity_fields(dict(device))
        found.append({**named, "device_id": r["device_id"], "name": named["display_name"],
                      "last_seen": r["last_seen"], "domain": r["domain"]})
    return found


def _state() -> dict:
    with get_conn() as conn:
        saved = models.get_settings(conn)
        devices = _devices_detected(conn)
    origin = saved.get(bypass.SETTING_ORIGIN)
    if origin not in bypass.DEFAULT_REASONS:
        origin = "chosen"
    return {
        "block_canaries": bypass.setting_on(saved, bypass.SETTING_CANARIES, False),
        "block_public_doh": bypass.setting_on(saved, bypass.SETTING_PUBLIC_DOH, False),
        "detect_encrypted_dns": bypass.setting_on(saved, bypass.SETTING_DETECT, True),
        "canary_default_reason": bypass.DEFAULT_REASONS[origin],
        "canaries": list(bypass.CANARIES),
        "resolvers": {"count": len(bypass.PUBLIC_RESOLVERS), "list": list(bypass.PUBLIC_RESOLVERS)},
        "devices_detected": devices,
    }


@router.get("/dns/bypass", summary="DNS-bypass prevention settings and devices detected bypassing")
def get_bypass():
    return _state()


@router.put(
    "/dns/bypass",
    summary="Update DNS-bypass prevention settings",
    dependencies=[Depends(require_token)],
)
def put_bypass(update: dict):
    values: dict[str, str] = {}
    key_map = {"block_canaries": bypass.SETTING_CANARIES,
               "block_public_doh": bypass.SETTING_PUBLIC_DOH,
               "detect_encrypted_dns": bypass.SETTING_DETECT}
    for field, setting in key_map.items():
        if field in update:
            if not isinstance(update[field], bool):
                raise HTTPException(status_code=400, detail=f"{field} must be true or false")
            values[setting] = "true" if update[field] else "false"
    unknown = set(update) - set(key_map)
    if unknown:
        raise HTTPException(
            status_code=400, detail=f"Unknown setting: {', '.join(sorted(unknown))}"
        )
    if bypass.SETTING_CANARIES in values:
        values[bypass.SETTING_ORIGIN] = "chosen"
    if values:
        with get_conn() as conn:
            models.set_settings(conn, values)
        proxy = services.dns_proxy
        if proxy is not None:
            proxy.cache.discard_names(
                lambda name: bypass.match_canary(name) is not None
                or bypass.match_resolver(name) is not None
            )
    return _state()
