"""Read the local trip archive written by sync."""

import json
from datetime import datetime
from pathlib import Path

from . import config

MI_TO_KM = 1.609344

# What each trip was for, set by the user with `comma-cli tag`. It is user
# input, not derived data: sync never rewrites it, and it needs backing up.
USES = ("business", "private")
USE_FILE = "use.json"


def local(ms) -> datetime | None:
    """Epoch milliseconds as an aware datetime in the display time zone."""
    if not ms:
        return None
    if config.TZ:
        return datetime.fromtimestamp(ms / 1000, tz=config.TZ)
    return datetime.fromtimestamp(ms / 1000).astimezone()


def now() -> datetime:
    return datetime.now(config.TZ) if config.TZ else datetime.now().astimezone()


def _json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return default


def trips() -> list:
    """Every archived trip, oldest first."""
    rows = []
    if not config.DATA_DIR.is_dir():
        return rows
    for folder in config.DATA_DIR.iterdir():
        route = _json(folder / "route.json", None) if folder.is_dir() else None
        if not route:
            continue
        locations = _json(folder / "locations.json", {})
        use = _json(folder / USE_FILE, {})
        start_ms, end_ms = route.get("start_time_utc_millis"), route.get("end_time_utc_millis")
        distance = route.get("distance", route.get("length"))
        rows.append({
            "id": folder.name.split("_", 1)[-1],
            "folder": folder,
            "route": route.get("fullname", folder.name),
            "device": route.get("device_alias") or route.get("dongle_id", ""),
            "start": local(start_ms),
            "end": local(end_ms),
            "minutes": round((end_ms - start_ms) / 60000, 1) if start_ms and end_ms else None,
            "km": round(distance * MI_TO_KM, 1) if distance is not None else None,
            "from": locations.get("start") or "",
            "to": locations.get("end") or "",
            "complete": (folder / ".complete").exists(),
            "use": use.get("use"),
            "reason": use.get("reason", ""),
            "raw": route,
        })
    rows.sort(key=lambda t: t["raw"].get("start_time_utc_millis") or 0)
    return rows


def find(key: str) -> dict:
    matches = [t for t in trips() if key in t["folder"].name]
    if len(matches) != 1:
        raise SystemExit(f"{len(matches)} trips match {key!r}")
    return matches[0]


def set_use(trip: dict, use: str | None, reason: str = "") -> None:
    """Record what a trip was for; use=None removes the record."""
    path = trip["folder"] / USE_FILE
    if use is None:
        path.unlink(missing_ok=True)
        return
    path.write_text(json.dumps(
        {"use": use, "reason": reason, "tagged": now().isoformat(timespec="seconds")}, indent=2))


def as_json(trip: dict) -> dict:
    return {
        "id": trip["id"],
        "route": trip["route"],
        "device": trip["device"],
        "start": trip["start"].isoformat() if trip["start"] else None,
        "end": trip["end"].isoformat() if trip["end"] else None,
        "minutes": trip["minutes"],
        "km": trip["km"],
        "from": trip["from"],
        "to": trip["to"],
        "complete": trip["complete"],
        "use": trip["use"],
        "reason": trip["reason"],
    }
