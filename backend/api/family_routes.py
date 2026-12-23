"""Family profiles: people, device assignment, pauses, weekly bedtimes, summary."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator

from backend import category_choices, family, services
from backend.activity import record_event
from backend.api.category_routes import fetch_missing_lists, list_state, record_choice
from backend.api.deps import PathId, RowId, require_token
from backend.db import get_conn, models
from backend.dns import category_lists
from backend.dns.policy import is_valid_clock
from backend.protection import is_blocking
from backend.timeline import PAUSE_WORDS

router = APIRouter(tags=["Family"])

Role = Literal["kid", "teen", "adult", "guest"]
Duration = Literal["15m", "1h", "tomorrow", "until_resumed"]
_CLOCK = r"^\d{2}:\d{2}(:\d{2})?$"


def _name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Name can't be empty.")
    return value


class PersonCreate(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    emoji: str | None = Field(default=None, max_length=16)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    role: Role = "kid"

    _strip = field_validator("name")(_name)


class PersonUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    emoji: str | None = Field(default=None, max_length=16)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    role: Role | None = None

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return _name(value) if value is not None else None


class DeviceIds(BaseModel):
    device_ids: list[RowId] = Field(max_length=200)


class PauseRequest(BaseModel):
    duration: Duration


class ScheduleUpdate(BaseModel):
    """Bedtimes per night type. A null pair clears that night type.

    school = Sun, Mon, Tue, Wed, Thu nights; weekend = Fri, Sat nights
    (a night is named for the evening its window starts).
    """

    school_start: str | None = Field(default=None, pattern=_CLOCK)
    school_end: str | None = Field(default=None, pattern=_CLOCK)
    weekend_start: str | None = Field(default=None, pattern=_CLOCK)
    weekend_end: str | None = Field(default=None, pattern=_CLOCK)

    @model_validator(mode="after")
    def _pairs(self):
        for prefix in ("school", "weekend"):
            start, end = getattr(self, f"{prefix}_start"), getattr(self, f"{prefix}_end")
            if (start is None) != (end is None):
                raise ValueError(f"Set both {prefix}_start and {prefix}_end, or neither.")
            for value in (start, end):
                if value is not None and not is_valid_clock(value):
                    raise ValueError("Use a 24-hour time like 21:00.")
        return self


class DeviceChoice(BaseModel):
    device_id: int = Field(ge=1, le=2**31 - 1)
    category: str = Field(max_length=40)
    mode: Literal["on", "off"]


class CategoryChoices(BaseModel):
    """Only the categories being changed. ``inherit`` = same as home.

    ``device_choices`` puts back choices that single devices had of their own (an undo).
    """

    choices: dict[str, Literal["on", "off", "inherit"]] = Field(min_length=1, max_length=20)
    device_choices: list[DeviceChoice] = Field(default_factory=list, max_length=2000)

    @field_validator("choices")
    @classmethod
    def _choosable(cls, value: dict[str, str]) -> dict[str, str]:
        for category in value:
            if category not in category_lists.INFO:
                raise ValueError("Unknown category.")
            if category not in category_choices.CHOICES:
                raise ValueError("Malware and phishing protection is always on for everyone.")
        return value


def _person_or_404(conn, person_id: int):
    row = family.get_person(conn, person_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Person not found")
    return row


def _check_devices(conn, device_ids: list[int]) -> None:
    for device_id in set(device_ids):
        if models.get_device(conn, device_id) is None:
            raise HTTPException(status_code=404, detail=f"Device {device_id} not found")


def _person_response(conn, person_id: int) -> dict:
    return family.person_dict(conn, family.get_person(conn, person_id))


@router.get("/people", summary="List family members and their devices")
def list_people():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM people ORDER BY id").fetchall()
        return [family.person_dict(conn, row) for row in rows]


@router.post("/people", summary="Add a family member", status_code=201, dependencies=[Depends(require_token)])
def create_person(body: PersonCreate):
    with get_conn() as conn:
        if family.name_taken(conn, body.name):
            raise HTTPException(status_code=409, detail="Someone with that name already exists")
        now = family._now_iso()
        cur = conn.execute(
            """INSERT INTO people (name, emoji, color, role, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (body.name, body.emoji, body.color, body.role, now, now),
        )
        person_id = int(cur.lastrowid or 0)
        record_event(
            conn, "person_created", f"Added {body.name} ({body.role})", meta={"person_id": person_id}
        )
        return _person_response(conn, person_id)


@router.get("/people/{person_id}", summary="Get one family member")
def get_person(person_id: PathId):
    with get_conn() as conn:
        _person_or_404(conn, person_id)
        return _person_response(conn, person_id)


@router.patch("/people/{person_id}", summary="Update a family member", dependencies=[Depends(require_token)])
def update_person(person_id: PathId, body: PersonUpdate):
    values = body.model_dump(exclude_unset=True)
    with get_conn() as conn:
        _person_or_404(conn, person_id)
        if values.get("name") is None:
            values.pop("name", None)
        if values.get("role") is None:
            values.pop("role", None)
        if "name" in values and family.name_taken(conn, values["name"], person_id):
            raise HTTPException(status_code=409, detail="Someone with that name already exists")
        if values:
            assignments = ", ".join(f"{key} = ?" for key in values)
            conn.execute(
                f"UPDATE people SET {assignments}, updated_at = ? WHERE id = ?",  # nosec B608
                (*values.values(), family._now_iso(), person_id),
            )
        return _person_response(conn, person_id)


@router.delete("/people/{person_id}", summary="Remove a family member", dependencies=[Depends(require_token)])
def delete_person(person_id: PathId):
    with get_conn() as conn:
        _person_or_404(conn, person_id)
        unassigned = [
            r["id"] for r in conn.execute("SELECT id FROM devices WHERE person_id = ?", (person_id,))
        ]
        family.delete_person(conn, person_id)
        record_event(
            conn, "person_deleted", "Removed a family member"
        )
    return {"deleted": True, "unassigned_device_ids": unassigned}


@router.put(
    "/people/{person_id}/devices",
    summary="Replace the devices assigned to a family member",
    dependencies=[Depends(require_token)],
)
def set_person_devices(person_id: PathId, body: DeviceIds):
    """Replace the person's device set (devices move from any other person)."""
    with get_conn() as conn:
        _person_or_404(conn, person_id)
        _check_devices(conn, body.device_ids)
        family.assign_devices(conn, person_id, body.device_ids, replace=True)
        return _person_response(conn, person_id)


@router.post(
    "/people/{person_id}/devices",
    summary="Assign more devices to a family member",
    dependencies=[Depends(require_token)],
)
def add_person_devices(person_id: PathId, body: DeviceIds):
    with get_conn() as conn:
        _person_or_404(conn, person_id)
        _check_devices(conn, body.device_ids)
        family.assign_devices(conn, person_id, body.device_ids)
        return _person_response(conn, person_id)


@router.delete(
    "/people/{person_id}/devices/{device_id}",
    summary="Unassign one device from a family member",
    dependencies=[Depends(require_token)],
)
def remove_person_device(person_id: PathId, device_id: PathId):
    with get_conn() as conn:
        _person_or_404(conn, person_id)
        owned = conn.execute(
            "SELECT 1 FROM devices WHERE id = ? AND person_id = ?", (device_id, person_id)
        ).fetchone()
        if owned is None:
            raise HTTPException(status_code=404, detail="Device is not assigned to this person")
        family.unassign_devices(conn, [device_id])
        return _person_response(conn, person_id)


@router.post(
    "/people/{person_id}/pause",
    summary="Pause internet for all of a family member's devices",
    dependencies=[Depends(require_token)],
)
def pause_person(person_id: PathId, body: PauseRequest):
    with get_conn() as conn:
        person = _person_or_404(conn, person_id)
        until = family.pause_person(conn, person_id, body.duration)
        record_event(
            conn,
            "person_paused",
            f"Paused internet for {person['name']} {PAUSE_WORDS[body.duration]}",
            meta={"person_id": person_id, "duration": body.duration, "paused_until": until},
        )
        return _person_response(conn, person_id)


@router.delete(
    "/people/{person_id}/pause",
    summary="Resume internet for a family member",
    dependencies=[Depends(require_token)],
)
def resume_person(person_id: PathId):
    with get_conn() as conn:
        person = _person_or_404(conn, person_id)
        family.resume_person(conn, person_id)
        record_event(
            conn, "person_resumed", f"Resumed internet for {person['name']}", meta={"person_id": person_id}
        )
        return _person_response(conn, person_id)


@router.get("/people/{person_id}/summary", summary="Activity summary for one family member")
def person_summary(person_id: PathId):
    with get_conn() as conn:
        _person_or_404(conn, person_id)
        return family.person_summary(conn, person_id)


@router.put(
    "/people/{person_id}/schedule",
    summary="Set a family member's bedtime schedule",
    dependencies=[Depends(require_token)],
)
def set_person_schedule(person_id: PathId, body: ScheduleUpdate):
    with get_conn() as conn:
        person = _person_or_404(conn, person_id)
        conn.execute(
            """UPDATE people SET school_start = ?, school_end = ?, weekend_start = ?,
                   weekend_end = ?, updated_at = ? WHERE id = ?""",
            (
                body.school_start, body.school_end, body.weekend_start, body.weekend_end,
                family._now_iso(), person_id,
            ),
        )
        family.apply_person_settings_to_devices(conn, person_id)
        record_event(
            conn,
            "bedtime_changed",
            f"Updated bedtimes for {person['name']}",
            meta={"person_id": person_id, **body.model_dump()},
        )
        return _person_response(conn, person_id)


def _categories_response(conn, person_id: int) -> dict:
    household = category_lists.household_choices(models.get_settings(conn))
    modes = category_choices.person_modes(conn, person_id)
    blocked = category_choices.blocked_for_person(household, modes)
    return {
        "person": _person_response(conn, person_id),
        "categories": [
            {
                "id": c, "name": category_lists.INFO[c]["name"],
                "always_on": category_lists.INFO[c]["always_on"],
                "household_enabled": household[c],
                "mode": modes.get(c, "inherit"),
                "effective_enabled": category_lists.INFO[c]["always_on"] or c in blocked,
                "list_state": list_state(c),
            }
            for c in category_lists.ORDER
        ],
        # Devices of this person with a later choice of their own, which wins on that device.
        "device_choices": category_choices.own_choices_on_devices_of(conn, person_id),
        "presets": [
            {"id": name, "blocks": list(blocks)}
            for name, blocks in category_choices.PRESETS.items()
        ],
        "protection_on": is_blocking(services.dns_proxy),
    }


@router.get("/people/{person_id}/categories", summary="What is blocked for a family member")
def get_person_categories(person_id: PathId):
    with get_conn() as conn:
        _person_or_404(conn, person_id)
        return _categories_response(conn, person_id)


@router.put(
    "/people/{person_id}/categories",
    summary="Choose what to block for a family member, on all their devices",
    dependencies=[Depends(require_token)],
)
def set_person_categories(person_id: PathId, body: CategoryChoices):
    """Applies to every device of this person now, and to devices added later. A choice
    already made for one device in these categories is replaced: the later choice wins.
    ``undo`` in the reply is the body that puts everything back, those device choices too."""
    modes = {c: None if mode == "inherit" else mode for c, mode in body.choices.items()}
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")  # so "undo" is exactly what this change replaces
        person = _person_or_404(conn, person_id)
        before = category_choices.person_modes(conn, person_id)
        undo = {
            "choices": {c: before.get(c, "inherit") for c in modes},
            "device_choices": [
                {key: choice[key] for key in ("device_id", "category", "mode")}
                for choice in category_choices.own_choices_on_devices_of(conn, person_id)
                if choice["category"] in modes
            ],
        }
        family.set_person_categories(
            conn, person_id, modes,
            [(c.device_id, c.category, c.mode) for c in body.device_choices],
        )
        changed = [c for c, mode in modes.items() if before.get(c) != mode]
        if changed:
            record_choice(
                conn, changed, person["name"], modes[changed[0]], person_id=person_id
            )
        reply = {**_categories_response(conn, person_id), "undo": undo}
    if "on" in modes.values():
        fetch_missing_lists()
    return reply


@router.post(
    "/devices/{device_id}/pause",
    summary="Pause internet for one device",
    dependencies=[Depends(require_token)],
)
def pause_device(device_id: PathId, body: PauseRequest):
    with get_conn() as conn:
        if models.get_device(conn, device_id) is None:
            raise HTTPException(status_code=404, detail="Device not found")
        until = family.pause_device(conn, device_id, body.duration)
        record_event(
            conn,
            "device_paused",
            f"Paused {PAUSE_WORDS[body.duration]}",  # the timeline adds the device's name
            device_id=device_id,
            meta={"duration": body.duration, "paused_until": until},
        )
        return _device_pause_response(conn, device_id)


@router.delete(
    "/devices/{device_id}/pause",
    summary="Resume internet for one device",
    dependencies=[Depends(require_token)],
)
def resume_device(device_id: PathId):
    with get_conn() as conn:
        if models.get_device(conn, device_id) is None:
            raise HTTPException(status_code=404, detail="Device not found")
        family.resume_device(conn, device_id)
        record_event(conn, "device_resumed", "Internet turned back on", device_id=device_id)
        return _device_pause_response(conn, device_id)


def _device_pause_response(conn, device_id: int) -> dict:
    policy = models.get_device_policy(conn, device_id)
    now = family.household_now(models.get_setting(conn, "household_timezone"))
    return {"device_id": device_id, **family.pause_view(policy.get("paused_until"), now)}
