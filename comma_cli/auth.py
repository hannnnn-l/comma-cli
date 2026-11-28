"""Get a new comma JWT through Google sign-in, without a local web server.

Same OAuth client openpilot's tools/lib/auth.py uses. api.comma.ai's
redirect endpoint bounces the browser to http://localhost:<port>/auth/?code=...
which fails to load (nothing listens there) — the user copies that URL back,
and the one-time login code in it is exchanged for a JWT from any machine.
"""

from urllib.parse import parse_qs, urlencode, urlparse

import requests

from . import config, token

GOOGLE_CLIENT_ID = "45471411055-ornt4svd2miog6dnopve7qtmh5mnu6id.apps.googleusercontent.com"

# api.comma.ai only accepts a literal "localhost:<port>" in state; the port
# is arbitrary because the final page is never served.
CALLBACK_HOST = "localhost:7000"


def login_url() -> str:
    params = {
        "redirect_uri": f"{config.API_BASE}/v2/auth/g/redirect/",
        "state": f"service,{CALLBACK_HOST}",
        "type": "web_server",
        "client_id": GOOGLE_CLIENT_ID,
        "response_type": "code",
        "scope": "https://www.googleapis.com/auth/userinfo.email",
        "prompt": "select_account",
    }
    return "https://accounts.google.com/o/oauth2/auth?" + urlencode(params)


def exchange_code(code: str, provider: str) -> str:
    resp = requests.post(
        f"{config.API_BASE}/v2/auth/",
        data={"code": code, "provider": provider},
        timeout=30,
    )
    try:
        data = resp.json()
    except ValueError:
        data = {}
    jwt = data.get("access_token")
    if not jwt:
        raise RuntimeError(
            data.get("description") or data.get("error") or f"HTTP {resp.status_code}"
        )
    return jwt


def fetch_me(jwt: str):
    """Verify a token against the comma server; returns the account dict or None."""
    resp = requests.get(
        f"{config.API_BASE}/v1/me/",
        headers={"Authorization": f"JWT {jwt}"},
        timeout=30,
    )
    return resp.json() if resp.ok else None


def set_token(pasted: str) -> dict:
    """Accept the localhost redirect URL after sign-in, or a raw JWT from
    https://jwt.comma.ai. Verifies it, stores it, returns the account."""
    pasted = pasted.strip()
    if "code=" in pasted:
        qs = parse_qs(urlparse(pasted).query)
        code = (qs.get("code") or [""])[0]
        provider = (qs.get("provider") or ["g"])[0]
        jwt = exchange_code(code, provider)
    else:
        jwt = pasted
    me = fetch_me(jwt)
    if me is None:
        raise RuntimeError("token rejected by api.comma.ai")
    token.save(jwt)
    return me
