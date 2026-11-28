import pytest
import requests

from comma_cli import api as api_mod
from comma_cli.api import AuthError, CommaApi


def response(status, body=b"{}", headers=None):
    r = requests.Response()
    r.status_code = status
    r._content = body
    r.headers.update(headers or {})
    return r


@pytest.fixture
def client(monkeypatch):
    sleeps = []
    monkeypatch.setattr(api_mod.time, "sleep", sleeps.append)
    c = CommaApi("jwt")
    c.sleeps = sleeps

    def serve(*responses):
        queue = list(responses)

        def get(url, params=None, timeout=None):
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        monkeypatch.setattr(c.session, "get", get)
    c.serve = serve
    return c


def test_rate_limit_waits_and_retries(client):
    client.serve(response(429), response(429, headers={"Retry-After": "12"}), response(200, b'{"ok": 1}'))
    assert client.get("/v1/route/x/files") == {"ok": 1}
    assert client.sleeps == [60, 12]


def test_rate_limit_gives_up_eventually(client):
    client.serve(*[response(429)] * (api_mod.RATE_LIMIT_RETRIES + 1))
    with pytest.raises(requests.HTTPError):
        client.get("/v1/route/x/files")


def test_401_raises_auth_error(client):
    client.serve(response(401))
    with pytest.raises(AuthError):
        client.get("/v1/me/")


def test_server_and_network_errors_are_retried(client):
    client.serve(response(502), requests.ConnectionError("down"), response(200, b"[]"))
    assert client.get("/v1/me/devices/") == []
    assert client.sleeps == [5, 10]


def test_server_errors_give_up_after_retries(client):
    client.serve(response(500), response(500), response(500))
    with pytest.raises(requests.HTTPError):
        client.get("/v1/me/")


def test_client_errors_are_not_retried(client):
    client.serve(response(404))
    with pytest.raises(requests.HTTPError):
        client.get("/v1/route/missing/")
    assert client.sleeps == []


def test_missing_token():
    with pytest.raises(AuthError):
        CommaApi("")
