"""Who chose what to block: the home, a person, or one device.

There are three layers and the nearest one wins: a device's own choice, then the choice
in its owner's profile, then the household switch.

The DNS proxy must not work that out on every lookup. It only knows the one table it
already keeps in its policy snapshot, ``device_category_overrides`` (one ``on``/``off``
per device and category). So a person's choice is *written* there for each of their
devices, by ``family.apply_person_settings_to_devices`` and the functions below, and
``device_category_person`` remembers which of those rows came from a profile and what the
device's own choice was before. Removing the person puts that own choice back.

"Later wins" between a person and their device: changing a category for the person (or
giving the person a device) applies it to the device; choosing something for that one
device afterwards wins from then on, until the person's choice is changed again.
"""
from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping

from backend.db import models
from backend.dns import categories as cat
from backend.dns import category_lists as lists
from backend.insights.naming import identity_fields

# What a parent can choose. Malware and phishing is always on and never listed here.
CHOICES = tuple(c for c in lists.ORDER if not lists.INFO[c]["always_on"])

# Starting points a parent can change afterwards. Each lists exactly what it blocks;
# every category it leaves out goes back to "same as home". None of them allows anything.
PRESETS: dict[str, tuple[str, ...]] = {
    "young_child": (cat.ADS_TRACKERS, cat.ADULT, cat.GAMBLING, cat.SOCIAL),
    "teen": (cat.ADULT, cat.GAMBLING),
    "adult": (),
}

HOME, PERSON, DEVICE, ALWAYS = "home", "person", "device", "always"


# --- reading ----------------------------------------------------------------------

def person_modes(conn, person_id: int) -> dict[str, str]:
    """The person's own choices: ``{category: "on" | "off"}``, no entry = same as home."""
    return {
        row["category"]: row["mode"] for row in conn.execute(
            "SELECT category, mode FROM person_category_choices WHERE person_id = ?", (person_id,)
        ).fetchall() if row["category"] in CHOICES
    }


def own_modes(conn, device_id: int) -> dict[str, str]:
    """Only what was chosen for this one device, without what its owner's profile wrote."""
    return {
        row["category"]: row["mode"] for row in conn.execute(
            """SELECT o.category, o.mode FROM device_category_overrides o
               LEFT JOIN device_category_person p
                      ON p.device_id = o.device_id AND p.category = o.category
               WHERE o.device_id = ? AND p.device_id IS NULL""", (device_id,),
        ).fetchall() if row["category"] in CHOICES
    }


def own_choices_on_devices_of(conn, person_id: int) -> list[dict]:
    """The person's devices that have a choice of their own, for "these are different".

    ``device`` holds the naming fields, so the dashboard can say a description of ours
    ("Espressif smart device") in the reader's language.
    """
    out = []
    for row in conn.execute("SELECT id FROM devices WHERE person_id = ? ORDER BY id", (person_id,)):
        modes = own_modes(conn, row["id"])
        if not modes:
            continue
        device = identity_fields(models.get_device(conn, row["id"]) or {})
        out += [
            {"device_id": row["id"], "device_name": device["display_name"], "device": device,
             "category": c, "mode": modes[c]}
            for c in CHOICES if c in modes
        ]
    return out


def blocked_for_person(household: dict[str, bool], modes: dict[str, str]) -> list[str]:
    """Categories set to be blocked for a person, home choices included, threats left out."""
    return [c for c in CHOICES if (modes[c] == "on" if c in modes else household[c])]


def differing_devices(
    conn, person_id: int, household: dict[str, bool], modes: dict[str, str]
) -> list[dict]:
    """The person's devices where something else is blocked than their profile says."""
    blocked = blocked_for_person(household, modes)
    different = {
        choice["device_id"]: {key: choice[key] for key in ("device_id", "device_name", "device")}
        for choice in own_choices_on_devices_of(conn, person_id)
        if (choice["mode"] == "on") != (choice["category"] in blocked)
    }
    return list(different.values())


def overview(conn) -> tuple[dict[str, int], dict[str, list[dict]]]:
    """Per category: how many devices have a choice of their own, and which people do."""
    devices = {
        row["category"]: row["n"] for row in conn.execute(
            """SELECT o.category, COUNT(*) AS n FROM device_category_overrides o
               LEFT JOIN device_category_person p
                      ON p.device_id = o.device_id AND p.category = o.category
               WHERE p.device_id IS NULL GROUP BY o.category"""
        ).fetchall()
    }
    people: dict[str, list[dict]] = {}
    for row in conn.execute(
        """SELECT c.category, c.mode, people.id, people.name FROM person_category_choices c
           JOIN people ON people.id = c.person_id ORDER BY people.name COLLATE NOCASE, people.id"""
    ).fetchall():
        people.setdefault(row["category"], []).append(
            {"person_id": row["id"], "name": row["name"], "mode": row["mode"]}
        )
    return devices, people


def decided_by(conn, category: str, device: dict | None) -> dict:
    """Whose choice settles ``category`` for this device (or for the home)."""
    nobody = {"person_id": None, "person_name": None}
    if lists.INFO[category]["always_on"]:
        return {"scope": ALWAYS, **nobody}
    if device is not None:
        row = conn.execute(
            """SELECT o.mode, w.person_id, people.name FROM device_category_overrides o
               LEFT JOIN device_category_person w
                      ON w.device_id = o.device_id AND w.category = o.category
               LEFT JOIN people ON people.id = w.person_id
               WHERE o.device_id = ? AND o.category = ?""", (device["id"], category),
        ).fetchone()
        if row is not None and row["person_id"] is not None:
            return {"scope": PERSON, "person_id": row["person_id"], "person_name": row["name"]}
        if row is not None:
            return {"scope": DEVICE, **nobody}
    return {"scope": HOME, **nobody}


# --- writing ----------------------------------------------------------------------

def save_person_modes(conn, person_id: int, modes: Mapping[str, str | None]) -> None:
    """Store choices in the profile; ``None`` means "same as home". Devices are not touched."""
    for category, mode in modes.items():
        if mode is None:
            conn.execute(
                "DELETE FROM person_category_choices WHERE person_id = ? AND category = ?",
                (person_id, category),
            )
        else:
            conn.execute(
                """INSERT INTO person_category_choices (person_id, category, mode) VALUES (?, ?, ?)
                   ON CONFLICT(person_id, category) DO UPDATE SET mode = excluded.mode""",
                (person_id, category, mode),
            )


def apply_person_modes(
    conn, person_id: int, device_ids: Iterable[int], *, over_own: Collection[str] = ()
) -> None:
    """Write the person's choices onto these devices.

    A device's own choice is left alone, except for the categories in ``over_own``: those
    were just chosen for the person, which makes them the later choice.
    """
    modes = person_modes(conn, person_id)
    for device_id in device_ids:
        own = own_modes(conn, device_id)
        for category in CHOICES:
            mode = modes.get(category)
            if mode is None:
                _put_back(conn, device_id, category)
            elif category not in own:
                _write(conn, device_id, category, mode, person_id)
            elif category in over_own:
                _write(conn, device_id, category, mode, person_id, own_mode=own[category])


def clear_person_modes(conn, device_ids: Iterable[int]) -> None:
    """Take a person's choices off these devices, putting back what each had before."""
    for device_id in device_ids:
        for category in CHOICES:
            _put_back(conn, device_id, category)


def set_device_mode(conn, device_id: int, category: str, mode: str | None) -> None:
    """A choice made for one device. ``None`` = follow its owner, or the home without one."""
    lists.set_device_mode(conn, device_id, category, mode)
    if mode is None:
        owner = conn.execute("SELECT person_id FROM devices WHERE id = ?", (device_id,)).fetchone()
        if owner is not None and owner["person_id"] is not None:
            apply_person_modes(conn, owner["person_id"], [device_id])


def _write(
    conn, device_id: int, category: str, mode: str, person_id: int, own_mode: str | None = None
) -> None:
    conn.execute(
        """INSERT INTO device_category_overrides (device_id, category, mode) VALUES (?, ?, ?)
           ON CONFLICT(device_id, category) DO UPDATE SET mode = excluded.mode""",
        (device_id, category, mode),
    )
    # An own choice set aside earlier stays remembered when only the person's mode changes.
    conn.execute(
        """INSERT INTO device_category_person (device_id, category, person_id, own_mode)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(device_id, category) DO UPDATE SET person_id = excluded.person_id""",
        (device_id, category, person_id, own_mode),
    )


def _put_back(conn, device_id: int, category: str) -> None:
    row = conn.execute(
        "SELECT own_mode FROM device_category_person WHERE device_id = ? AND category = ?",
        (device_id, category),
    ).fetchone()
    if row is not None:  # set_device_mode also drops the "came from a person" note
        lists.set_device_mode(conn, device_id, category, row["own_mode"])
