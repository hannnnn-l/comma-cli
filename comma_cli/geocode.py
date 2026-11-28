"""Reverse-geocode coordinates to place names via Nominatim (OSM).

Results are cached in DATA_DIR/.geocode_cache.json keyed by rounded
coordinates, and requests are throttled to respect Nominatim's 1 req/s
usage policy.
"""

import json
import logging
import time

import requests

from . import __version__, config

log = logging.getLogger("geocode")

# Zoom 14 resolves to suburb / locality level, which matches what the
# comma connect UI shows (e.g. "Belconnen", "Canberra Airport").
ZOOM = 14
MIN_REQUEST_INTERVAL = 1.1  # seconds


class Geocoder:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = f"comma-cli/{__version__} (personal trip archive)"
        self.cache_path = config.GEOCODE_CACHE_PATH
        self.cache = {}
        if self.cache_path.exists():
            try:
                self.cache = json.loads(self.cache_path.read_text())
            except (json.JSONDecodeError, OSError):
                pass
        self._last_request = 0.0

    @staticmethod
    def _key(lat: float, lng: float) -> str:
        # ~110 m buckets: close-by trips share one lookup.
        return f"{lat:.3f},{lng:.3f}"

    @staticmethod
    def _label(data: dict) -> str:
        addr = data.get("address", {})
        place = data.get("name") or next(
            (addr[k] for k in ("suburb", "town", "village", "city_district", "neighbourhood")
             if addr.get(k)),
            "",
        )
        city = next(
            (addr[k] for k in ("city", "town", "municipality", "county") if addr.get(k)), ""
        )
        parts = [place]
        if city and city != place:
            parts.append(city)
        return ", ".join(p for p in parts if p)

    def _save_cache(self) -> None:
        try:
            self.cache_path.write_text(json.dumps(self.cache, indent=1))
        except OSError as e:
            log.warning("Could not write geocode cache: %s", e)

    def reverse(self, lat, lng) -> str:
        """Return a place label like 'Belconnen, Canberra', or '' on failure."""
        if not config.NOMINATIM_URL or lat is None or lng is None or (lat == 0 and lng == 0):
            return ""
        key = self._key(lat, lng)
        if key in self.cache:
            return self.cache[key]

        wait = self._last_request + MIN_REQUEST_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

        label = None
        for attempt in range(3):
            try:
                resp = self.session.get(
                    f"{config.NOMINATIM_URL}/reverse",
                    params={
                        "format": "jsonv2",
                        "lat": f"{lat:.6f}",
                        "lon": f"{lng:.6f}",
                        "zoom": ZOOM,
                        "addressdetails": 1,
                    },
                    timeout=config.REQUEST_TIMEOUT,
                )
                if resp.status_code == 429:
                    time.sleep(5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                label = self._label(resp.json())
                break
            except (requests.RequestException, ValueError) as e:
                log.warning("Reverse geocode failed for %s,%s: %s", lat, lng, e)
                return ""
        if label is None:
            log.warning("Reverse geocode rate-limited for %s,%s, giving up", lat, lng)
            return ""

        self.cache[key] = label
        self._save_cache()
        return label
