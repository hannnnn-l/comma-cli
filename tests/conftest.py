import json
from zoneinfo import ZoneInfo

import pytest
import zstandard

from comma_cli import config, qlog

DONGLE = "0123456789abcdef"
T0_MS = 1790700000000  # 2026-09-29 16:40 UTC = 2026-09-30 02:40 AEST


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    """Point every path at a temp archive; no geocoding, fixed time zone."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DATA_DIR_SOURCE", "default")
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / ".config" / "comma-cli" / "config.json")
    monkeypatch.delenv("COMMA_CLI_DATA_DIR", raising=False)
    monkeypatch.setattr(config, "LOG_PATH", tmp_path / "sync.log")
    monkeypatch.setattr(config, "LAST_SYNC_PATH", tmp_path / ".last_sync.json")
    monkeypatch.setattr(config, "LOCK_PATH", tmp_path / ".sync.lock")
    monkeypatch.setattr(config, "GEOCODE_CACHE_PATH", tmp_path / ".geocode_cache.json")
    monkeypatch.setattr(config, "NOMINATIM_URL", "")
    monkeypatch.setattr(config, "TZ", ZoneInfo("Australia/Sydney"))
    monkeypatch.delenv("COMMA_JWT", raising=False)
    return tmp_path


def qlog_bytes(seconds: int = 60, start_s: int = 0, cut: float = 1.0) -> bytes:
    """A zstd-compressed qlog: selfdriveState at 10 Hz (non-GPS events) and a GPS fix each second.
    cut < 1 truncates the event stream, like a qlog cut short at power-off."""
    events = []
    for i in range(seconds * 10):
        t = start_s + i / 10
        ev = qlog.log_capnp.Event.new_message()
        ev.logMonoTime = int(t * 1e9)
        ev.init("selfdriveState")
        events.append(ev.to_bytes())
        if i % 10 == 0:
            ev = qlog.log_capnp.Event.new_message()
            ev.logMonoTime = int(t * 1e9)
            gps = ev.init("gpsLocationExternal")
            gps.hasFix = True
            gps.latitude = -37.81 + t * 1e-4
            gps.longitude = 144.96
            gps.speed = 10.0  # m/s = 36 km/h
            gps.unixTimestampMillis = T0_MS + int(t * 1000)
            events.append(ev.to_bytes())
    raw = b"".join(events)
    return zstandard.ZstdCompressor().compress(raw[: int(len(raw) * cut)])


def make_route(n: int, segments: int = 2, start_ms: int = T0_MS, **extra) -> dict:
    route_id = f"{n:08x}--abcdef0123"
    return {
        "fullname": f"{DONGLE}|{route_id}",
        "dongle_id": DONGLE,
        "start_time_utc_millis": start_ms,
        "end_time_utc_millis": start_ms + segments * 60000,
        "distance": 1.0,  # miles
        "maxqlog": segments - 1,
        "start_lat": -37.81, "start_lng": 144.96, "end_lat": -37.80, "end_lng": 144.96,
        "platform": "TOYOTA_CAMRY", "version": "0.11.1",
        **extra,
    }


def write_trip(root, route: dict, locations=None):
    """An already-synced trip folder, as sync leaves it."""
    folder = root / route["fullname"].replace("|", "_")
    (folder / "qlogs").mkdir(parents=True)
    for seg in range(route["maxqlog"] + 1):
        (folder / "qlogs" / f"{seg}--qlog.zst").write_bytes(qlog_bytes(60, start_s=seg * 60))
    (folder / "route.json").write_text(json.dumps(route))
    (folder / ".complete").touch()
    (folder / "locations.json").write_text(json.dumps(locations or {"start": "A", "end": "B"}))
    return folder


class FakeApi:
    """Stands in for CommaApi: serves routes and their qlogs from memory."""

    def __init__(self, routes, broken=(), auth_error=False):
        self.routes = routes
        self.broken = set(broken)
        self.auth_error = auth_error
        self.files_calls = []

    def devices(self):
        return [{"dongle_id": DONGLE, "alias": "car"}]

    def routes_segments(self, dongle_id, start_ms, end_ms):
        if self.auth_error:
            from comma_cli.api import AuthError
            raise AuthError("API returned 401: JWT is invalid or expired")
        return self.routes

    def route_files(self, name):
        self.files_calls.append(name)
        if name in self.broken:
            raise RuntimeError("boom")
        route = next(r for r in self.routes if r["fullname"] == name)
        route_id = name.split("|")[1]
        return {"qlogs": [f"https://blob.example/{DONGLE}/{route_id}/{s}/qlog.zst?sig=x"
                          for s in range(route["maxqlog"] + 1)]}

    def download(self, url, dest):
        dest.write_bytes(qlog_bytes(seconds=60, start_s=int(url.split("/")[-2]) * 60))
