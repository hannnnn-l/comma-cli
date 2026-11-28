"""Sync trips from comma connect into per-trip folders under DATA_DIR.

One pass per run; scheduling is up to the caller. Without comma prime the
server keeps routes for only ~3 days, so the local archive is the long-term
record and a pass only needs to look at the last few days.

Per trip folder (<dongle_id>_<route>):
  route.json      trip metadata as listed by routes_segments
  qlogs/          one file per segment
  files.json      manifest of downloaded files
  .complete       every file the server listed was downloaded
  locations.json  start/end place names (geocode.py); rebuilt when a trip
                  re-syncs, because its end point may have moved
"""

import fcntl
import json
import logging
import time
from pathlib import Path
from urllib.parse import urlparse

from . import config, token
from .api import AuthError, CommaApi
from .geocode import Geocoder

log = logging.getLogger("sync")

COMPLETE_MARKER = ".complete"
DERIVED = ("locations.json",)


def route_folder_name(route: dict) -> str:
    # fullname looks like "0123456789abcdef|0000002a--5f1e9c3b7d"
    return route["fullname"].replace("|", "_")


def filename_from_url(url: str, file_type: str, index: int) -> str:
    """Derive a stable local name like 0--qlog.zst from a signed URL."""
    parts = [p for p in urlparse(url).path.split("/") if p]
    # URLs end with .../<route>/<segment>/<file>, e.g. .../0000002a--5f1e9c3b7d/3/qlog.zst
    if len(parts) >= 2 and parts[-2].isdigit():
        return f"{parts[-2]}--{parts[-1]}"
    return f"{index}--{parts[-1] if parts else file_type}"


def _max_segment(folder: Path, file_type: str) -> int:
    type_dir = folder / file_type
    if not type_dir.is_dir():
        return -1
    return max(
        (int(p.name.split("--")[0]) for p in type_dir.iterdir() if not p.name.endswith(".part")),
        default=-1,
    )


def needs_sync(folder: Path, route: dict) -> bool:
    """New trips, and trips the device has uploaded more qlogs for since the
    last pass: comma lists a route while the device is still uploading it."""
    if not (folder / COMPLETE_MARKER).exists():
        return True
    if "qlogs" not in config.FILE_TYPES or route.get("maxqlog") is None:
        return False
    return route["maxqlog"] > _max_segment(folder, "qlogs")


def sync_route(api: CommaApi, route: dict, device_alias: str, folder: Path) -> None:
    """Download one trip into its folder. Raises if any file failed."""
    log.info("Syncing trip %s", route["fullname"])
    folder.mkdir(parents=True, exist_ok=True)
    for name in (COMPLETE_MARKER, *DERIVED):
        (folder / name).unlink(missing_ok=True)

    route = dict(route, device_alias=device_alias)
    (folder / "route.json").write_text(json.dumps(route, indent=2))

    files = api.route_files(route["fullname"])
    manifest, failed = {}, 0
    for file_type in config.FILE_TYPES:
        urls = files.get(file_type) or []
        if not urls:
            continue
        type_dir = folder / file_type
        type_dir.mkdir(exist_ok=True)
        downloaded = []
        for i, url in enumerate(urls):
            name = filename_from_url(url, file_type, i)
            dest = type_dir / name
            if not dest.exists():
                try:
                    api.download(url, dest)
                except Exception as e:
                    log.error("  failed %s/%s: %s", file_type, name, e)
                    failed += 1
                    continue
            downloaded.append(name)
        manifest[file_type] = downloaded
        log.info("  %s: %d/%d files", file_type, len(downloaded), len(urls))

    (folder / "files.json").write_text(json.dumps(manifest, indent=2))
    if failed:
        raise RuntimeError(f"{failed} file(s) failed to download, will retry next sync")
    (folder / COMPLETE_MARKER).touch()


def name_places() -> None:
    """Reverse-geocode start and end of every trip still missing a place name."""
    geocoder = None
    for folder in sorted(config.DATA_DIR.iterdir()):
        route_json = folder / "route.json"
        if not folder.is_dir() or not route_json.exists():
            continue
        locations_json = folder / "locations.json"
        existing = json.loads(locations_json.read_text()) if locations_json.exists() else {}
        if existing.get("start") and existing.get("end"):
            continue
        route = json.loads(route_json.read_text())
        geocoder = geocoder or Geocoder()
        start = existing.get("start") or geocoder.reverse(route.get("start_lat"), route.get("start_lng"))
        end = existing.get("end") or geocoder.reverse(route.get("end_lat"), route.get("end_lng"))
        if start or end:
            locations_json.write_text(json.dumps({"start": start, "end": end}, indent=2))


def sync_once(api: CommaApi) -> dict:
    """One full pass: returns {"synced": n, "failed": ["<route>: <error>", ...]}."""
    result = {"synced": 0, "failed": []}
    now_ms = int(time.time() * 1000)
    start_ms = now_ms - config.LOOKBACK_DAYS * 86400 * 1000
    for device in api.devices():
        dongle_id = device["dongle_id"]
        alias = device.get("alias") or dongle_id
        routes = api.routes_segments(dongle_id, start_ms, now_ms)
        log.info("Device %s: %d trips on the server in the last %d days",
                 alias, len(routes), config.LOOKBACK_DAYS)
        for route in sorted(routes, key=lambda r: r.get("start_time_utc_millis", 0)):
            folder = config.DATA_DIR / route_folder_name(route)
            if not needs_sync(folder, route):
                continue
            try:
                sync_route(api, route, alias, folder)
                result["synced"] += 1
            except AuthError:
                raise
            except Exception as e:
                log.exception("Trip %s failed", route["fullname"])
                result["failed"].append(f"{route['fullname']}: {e}")
    name_places()
    log.info("Sync done: %d trip(s) synced, %d failed", result["synced"], len(result["failed"]))
    return result


def run() -> dict:
    """Sync once with the stored token and record the outcome in
    .last_sync.json. Raises on failure (AuthError for token problems).
    Waits if another sync is already running."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.LOCK_PATH, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        started = time.time()
        try:
            result = sync_once(CommaApi(token.get()))
        except Exception as e:
            log.exception("Sync failed")
            _record(started, error=str(e))
            raise
        _record(started, **result)
    return result


def _record(started: float, **result) -> None:
    config.LAST_SYNC_PATH.write_text(json.dumps({"at": int(started), **result}, indent=2))


def setup_logging(stderr: bool = False) -> None:
    """Log to DATA_DIR/sync.log; also to stderr when run by hand."""
    from logging.handlers import RotatingFileHandler

    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    handlers = [RotatingFileHandler(config.LOG_PATH, maxBytes=1 << 20, backupCount=2)]
    if stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )
