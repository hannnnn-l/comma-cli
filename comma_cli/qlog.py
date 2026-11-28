"""Read the GPS track of a trip from its downloaded qlogs (compressed capnp
event logs) on demand; nothing derived from them is stored.
"""

import bz2
import logging
import math
from pathlib import Path

import capnp
import zstandard

log = logging.getLogger("qlog")

capnp.remove_import_hook()
_SCHEMA_DIR = Path(__file__).parent / "cereal"
log_capnp = capnp.load(str(_SCHEMA_DIR / "log.capnp"), imports=[str(_SCHEMA_DIR)])

GPS_EVENTS = ("gpsLocation", "gpsLocationExternal")

# Below this GPS speed the car counts as standing still.
MOVING_KMH = 5


def _read_qlog_bytes(path: Path) -> bytes:
    if path.name.endswith(".bz2"):
        return bz2.decompress(path.read_bytes())
    with open(path, "rb") as f:
        # read_across_frames + tolerant read: final frame may be cut short
        reader = zstandard.ZstdDecompressor().stream_reader(f, read_across_frames=True)
        chunks = []
        try:
            while chunk := reader.read(1 << 20):
                chunks.append(chunk)
        except zstandard.ZstdError:
            pass  # truncated final frame — keep what we got
        return b"".join(chunks)


def events(path: Path):
    """Every event in one qlog, in log order."""
    data = _read_qlog_bytes(path)
    try:
        yield from log_capnp.Event.read_multiple_bytes(data, traversal_limit_in_words=2 ** 61)
    except capnp.lib.capnp.KjException:
        # qlogs are commonly truncated mid-message when the device powers
        # off; everything parsed up to that point is kept.
        log.debug("truncated qlog %s", path.name)


def qlogs(trip_folder: Path) -> list:
    """The trip's qlog files in segment order."""
    qlog_dir = trip_folder / "qlogs"
    if not qlog_dir.is_dir():
        return []
    files = [p for p in qlog_dir.iterdir() if not p.name.endswith(".part")]
    return sorted(files, key=lambda p: int(p.name.split("--")[0]))


def gps(trip_folder: Path) -> list:
    """GPS fixes of a trip: [{t, lat, lng, speed}], t in seconds from the first
    fix, speed in m/s (the shape of connect's coords.json)."""
    fixes = []
    for path in qlogs(trip_folder):
        try:
            for event in events(path):
                which = event.which()
                if which not in GPS_EVENTS:
                    continue
                g = getattr(event, which)
                if not g.hasFix or (g.latitude == 0 and g.longitude == 0):
                    continue
                fixes.append((g.unixTimestampMillis, g.latitude, g.longitude, g.speed))
        except Exception as e:
            log.warning("failed to parse %s: %s", path, e)
    fixes.sort()
    if not fixes:
        return []
    t0 = fixes[0][0]
    return [
        {"t": round((ms - t0) / 1000, 1), "lat": lat, "lng": lng, "speed": round(speed, 3)}
        for ms, lat, lng, speed in fixes
    ]


def haversine_km(a: dict, b: dict) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    return 12742 * math.asin(math.sqrt(h))


def gps_stats(points: list) -> dict:
    speeds = [p["speed"] * 3.6 for p in points]
    moving = [s for s in speeds if s > MOVING_KMH]
    return {
        "points": len(points),
        "km": round(sum(haversine_km(a, b) for a, b in zip(points, points[1:])), 1),
        "max_kmh": round(max(speeds)) if speeds else None,
        "moving_avg_kmh": round(sum(moving) / len(moving)) if moving else None,
    }
