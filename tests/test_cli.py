import base64
import json
import sys
import time

import pytest

from comma_cli import auth, cli, sync, token
from comma_cli.api import AuthError

from .conftest import T0_MS, make_route, write_trip

DAY_MS = 86400 * 1000


def run_cli(monkeypatch, capsys, *argv) -> str:
    monkeypatch.setattr(sys, "argv", ["comma-cli", *argv])
    cli.main()
    return capsys.readouterr().out


def jwt_expiring_in(days: float) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"exp": int(time.time() + days * 86400)}).encode())
    return f"h.{payload.decode().rstrip('=')}.s"


@pytest.fixture
def archive_trips(data_dir):
    write_trip(data_dir, make_route(1), {"start": "Glebe, Sydney", "end": "Newtown, Sydney"})
    write_trip(data_dir, make_route(2, start_ms=T0_MS + DAY_MS),
               {"start": "Newtown, Sydney", "end": "Glebe, Sydney"})
    write_trip(data_dir, make_route(3, start_ms=T0_MS + 40 * DAY_MS),
               {"start": "Glebe, Sydney", "end": "Braddon, Canberra"})


def test_trips_lists_local_times_and_totals(archive_trips, monkeypatch, capsys):
    out = run_cli(monkeypatch, capsys, "trips").splitlines()
    assert out[0].startswith("2026-09-30 Wed 02:40–02:42")
    assert "Glebe, Sydney → Newtown, Sydney" in out[0]
    assert out[-1] == "-- 3 trips, 4.8 km, 0.1 h"


def test_trips_filters(archive_trips, monkeypatch, capsys):
    out = run_cli(monkeypatch, capsys, "trips", "--since", "2026-10-01", "--place", "braddon")
    assert out.count("\n") == 2 and "Braddon" in out


def test_trips_json(archive_trips, monkeypatch, capsys):
    rows = json.loads(run_cli(monkeypatch, capsys, "trips", "--json", "--last", "1"))
    assert rows[0]["to"] == "Braddon, Canberra" and rows[0]["km"] == 1.6
    assert rows[0]["start"].startswith("2026-11-09T")


def test_stats_by_place(archive_trips, monkeypatch, capsys):
    out = run_cli(monkeypatch, capsys, "stats", "--by", "place").splitlines()
    assert [line[:18].strip() for line in out[:-1]] == [
        "Braddon, Canberra", "Glebe, Sydney", "Newtown, Sydney"]
    assert out[-1].startswith("-- 3 trips") and "destination" in out[-1]


def test_stats_by_month(archive_trips, monkeypatch, capsys):
    out = run_cli(monkeypatch, capsys, "stats", "--by", "month").splitlines()
    assert out[0].startswith("2026-09  1 trips") and out[1].startswith("2026-10  1 trips")


def test_trip_detail(archive_trips, monkeypatch, capsys):
    out = run_cli(monkeypatch, capsys, "trip", "00000002", "--path", "1")
    assert "TOYOTA_CAMRY" in out and "segments 2" in out
    assert "GPS 120 points" in out and "max 36 km/h" in out
    assert out.count(" min  -37.") == 2  # one point per minute from the qlogs


@pytest.fixture
def fake_sync(monkeypatch):
    def use(result=None, error=None):
        def fake_run():
            if error:
                raise error
            return result
        monkeypatch.setattr(sync, "run", fake_run)
    return use


def test_sync_lists_failed_trips(fake_sync, monkeypatch, capsys):
    fake_sync({"synced": 1, "failed": ["d|r1: boom"]})
    out = run_cli(monkeypatch, capsys, "sync")
    assert out.startswith("1 trips synced, 1 failed") and "d|r1: boom" in out


def test_sync_token_failure_says_how_to_renew(fake_sync, monkeypatch, capsys):
    fake_sync(error=AuthError("API returned 401: JWT is invalid or expired"))
    with pytest.raises(SystemExit) as e:
        run_cli(monkeypatch, capsys, "sync")
    assert "401" in str(e.value) and "set-token" in str(e.value)


def test_set_token_exchanges_redirect_url(monkeypatch):
    saved = {}
    monkeypatch.setattr(auth, "exchange_code", lambda code, provider: f"jwt-for-{code}-{provider}")
    monkeypatch.setattr(auth, "fetch_me", lambda jwt: {"email": "me@example.com"})
    monkeypatch.setattr(token, "save", lambda jwt: saved.update(jwt=jwt))
    me = auth.set_token("http://localhost:7000/auth/?provider=g&code=abc123\n")
    assert me["email"] == "me@example.com" and saved["jwt"] == "jwt-for-abc123-g"


def test_set_token_rejects_bad_token(monkeypatch):
    monkeypatch.setattr(auth, "fetch_me", lambda jwt: None)
    monkeypatch.setattr(token, "save", lambda jwt: pytest.fail("must not save"))
    with pytest.raises(RuntimeError):
        auth.set_token("not-a-jwt")


def test_token_expiry_decoding():
    assert token.days_left(jwt_expiring_in(10.5)) == 10
    assert token.expiry("garbage") is None


def test_tag_and_filter_by_use(archive_trips, monkeypatch, capsys):
    out = run_cli(monkeypatch, capsys, "tag", "business", "00000001", "00000003", "--reason", "site visit")
    assert out.count("business: site visit") == 2
    run_cli(monkeypatch, capsys, "tag", "private", "00000002")

    business = run_cli(monkeypatch, capsys, "trips", "--use", "business").splitlines()
    assert len(business) == 3 and business[-1].startswith("-- 2 trips")
    assert run_cli(monkeypatch, capsys, "trips", "--use", "untagged").startswith("-- 0 trips")

    rows = json.loads(run_cli(monkeypatch, capsys, "trips", "--json"))
    assert [(r["use"], r["reason"]) for r in rows] == [
        ("business", "site visit"), ("private", ""), ("business", "site visit")]


def test_stats_by_use_reports_business_share(archive_trips, monkeypatch, capsys):
    run_cli(monkeypatch, capsys, "tag", "business", "00000001")
    out = run_cli(monkeypatch, capsys, "stats", "--by", "use").splitlines()
    assert out[0].startswith("business  1 trips") and out[1].startswith("untagged  2 trips")
    assert out[-1].endswith("business use 33% of km")


def test_tag_clear_and_bad_id_writes_nothing(archive_trips, data_dir, monkeypatch, capsys):
    run_cli(monkeypatch, capsys, "tag", "private", "00000001")
    run_cli(monkeypatch, capsys, "tag", "clear", "00000001")
    assert not list(data_dir.glob("*/use.json"))
    with pytest.raises(SystemExit):
        run_cli(monkeypatch, capsys, "tag", "business", "00000002", "no-such-trip")
    assert not list(data_dir.glob("*/use.json"))
