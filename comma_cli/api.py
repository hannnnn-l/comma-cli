"""Minimal client for the comma connect API (https://api.comma.ai)."""

import logging
import time

import requests

from . import __version__, config

log = logging.getLogger(__name__)

USER_AGENT = f"comma-cli/{__version__}"

# Network errors and 5xx: retry with backoff. 429: comma rate-limits some
# endpoints (/v1/route/<route>/files to 5 calls a minute), so wait it out.
RETRIES = 3
RATE_LIMIT_RETRIES = 5
RATE_LIMIT_WAIT = 60


class AuthError(RuntimeError):
    """The JWT is missing, invalid or expired."""


class CommaApi:
    def __init__(self, jwt: str):
        if not jwt:
            raise AuthError("no JWT stored")
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"JWT {jwt}"
        self.session.headers["User-Agent"] = USER_AGENT
        # File downloads use pre-signed URLs (Azure SAS); sending the JWT
        # Authorization header there makes Azure return 403.
        self.download_session = requests.Session()
        self.download_session.headers["User-Agent"] = USER_AGENT

    def get(self, path: str, **params):
        url = f"{config.API_BASE}{path}"
        failures = rate_limited = 0
        while True:
            try:
                resp = self.session.get(url, params=params, timeout=config.REQUEST_TIMEOUT)
            except (requests.ConnectionError, requests.Timeout) as e:
                resp, error = None, e
            else:
                if resp.status_code == 401:
                    raise AuthError("API returned 401: JWT is invalid or expired")
                if resp.status_code == 429 and rate_limited < RATE_LIMIT_RETRIES:
                    rate_limited += 1
                    wait = int(resp.headers.get("Retry-After") or RATE_LIMIT_WAIT)
                    log.info("GET %s rate-limited, waiting %ss", path, wait)
                    time.sleep(wait)
                    continue
                if resp.status_code < 500:
                    resp.raise_for_status()
                    return resp.json()
                error = requests.HTTPError(f"{resp.status_code} from {path}", response=resp)
            failures += 1
            if failures == RETRIES:
                raise error
            wait = 5 * 2 ** (failures - 1)
            log.warning("GET %s failed (%s), retrying in %ss", path, error, wait)
            time.sleep(wait)

    def me(self) -> dict:
        return self.get("/v1/me/")

    def devices(self) -> list:
        return self.get("/v1/me/devices/")

    def routes_segments(self, dongle_id: str, start_ms: int, end_ms: int) -> list:
        """Routes (trips) for a device overlapping [start_ms, end_ms].
        Not in the public API docs; it is what connect.comma.ai itself uses."""
        return self.get(f"/v1/devices/{dongle_id}/routes_segments", start=start_ms, end=end_ms)

    def route_files(self, route_name: str) -> dict:
        """Signed download URLs (valid 1 h) for a route, keyed by file type."""
        return self.get(f"/v1/route/{route_name}/files")

    def location(self, dongle_id: str) -> dict:
        """Last GPS fix the device reported: {lat, lng, time (ms), ...}."""
        return self.get(f"/v1/devices/{dongle_id}/location")

    def stats(self, dongle_id: str) -> dict:
        """comma's own totals: {"all": {...}, "week": {...}}, distance in miles."""
        return self.get(f"/v1.1/devices/{dongle_id}/stats")

    def download(self, url: str, dest_path) -> None:
        """Stream a file to dest_path atomically (via a .part temp file)."""
        tmp = dest_path.with_suffix(dest_path.suffix + ".part")
        with self.download_session.get(url, stream=True, timeout=config.DOWNLOAD_TIMEOUT) as resp:
            resp.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1 << 20):
                    f.write(chunk)
        tmp.rename(dest_path)
