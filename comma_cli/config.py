"""Settings, all optional: the config file (~/.config/comma-cli/config.json) and the environment.

The config file holds what `comma-cli config` sets (today only the archive directory, `data_dir`).
An environment variable overrides the file.
"""

import json
import os
from datetime import tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

API_BASE = os.environ.get("COMMA_API_BASE", "https://api.comma.ai").rstrip("/")


def _config_dir() -> Path:
    if os.environ.get("COMMA_CLI_CONFIG_DIR"):
        return Path(os.environ["COMMA_CLI_CONFIG_DIR"]).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(xdg) / "comma-cli"


CONFIG_PATH = _config_dir() / "config.json"


def load_settings() -> dict:
    """The config file as a dict; {} when there is none."""
    if not CONFIG_PATH.exists():
        return {}
    try:
        data = json.loads(CONFIG_PATH.read_text())
    except (OSError, ValueError) as e:
        raise SystemExit(f"comma-cli: cannot read {CONFIG_PATH}: {e}")
    if not isinstance(data, dict):
        raise SystemExit(f"comma-cli: {CONFIG_PATH} must hold a JSON object")
    return data


def save_settings(settings: dict) -> None:
    """Write the config file atomically, owner-only."""
    CONFIG_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    tmp.write_text(json.dumps(settings, indent=2) + "\n")
    tmp.chmod(0o600)
    tmp.replace(CONFIG_PATH)


def default_data_dir() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(xdg) / "comma-cli"


def resolve_data_dir(settings: dict) -> tuple[Path, str]:
    """The archive directory and where it came from: the environment, the config file or the default."""
    if os.environ.get("COMMA_CLI_DATA_DIR"):
        return Path(os.environ["COMMA_CLI_DATA_DIR"]).expanduser(), "COMMA_CLI_DATA_DIR"
    if settings.get("data_dir"):
        return Path(settings["data_dir"]).expanduser(), str(CONFIG_PATH)
    return default_data_dir(), "default"


DATA_DIR, DATA_DIR_SOURCE = resolve_data_dir(load_settings())


def _tz() -> tzinfo | None:
    name = os.environ.get("COMMA_CLI_TZ")
    return ZoneInfo(name) if name else None  # None = system local time


TZ = _tz()

# comma keeps routes for ~3 days without prime; a week leaves headroom.
LOOKBACK_DAYS = int(os.environ.get("COMMA_CLI_LOOKBACK_DAYS", "7"))

# File types to download per trip, as named by /v1/route/<route>/files:
# qlogs, qcameras, logs, cameras, dcameras, ecameras. Only qlogs are small
# enough to keep for every trip, and they are what the summaries are built from.
FILE_TYPES = [
    t.strip() for t in os.environ.get("COMMA_CLI_FILE_TYPES", "qlogs").split(",") if t.strip()
]

# Reverse-geocoding of trip endpoints; set to an empty string to turn it off.
NOMINATIM_URL = os.environ.get(
    "COMMA_CLI_NOMINATIM_URL", "https://nominatim.openstreetmap.org"
).rstrip("/")

REQUEST_TIMEOUT = 60
DOWNLOAD_TIMEOUT = 600

LOG_PATH = DATA_DIR / "sync.log"
LAST_SYNC_PATH = DATA_DIR / ".last_sync.json"
LOCK_PATH = DATA_DIR / ".sync.lock"
GEOCODE_CACHE_PATH = DATA_DIR / ".geocode_cache.json"
