import json

import pytest

from comma_cli import sync
from comma_cli.api import AuthError

from .conftest import FakeApi, make_route, write_trip


def test_new_trips_are_downloaded(data_dir):
    api = FakeApi([make_route(1), make_route(2)])
    result = sync.sync_once(api)

    assert result == {"synced": 2, "failed": []}
    folder = data_dir / make_route(1)["fullname"].replace("|", "_")
    assert (folder / ".complete").exists()
    assert sorted(p.name for p in (folder / "qlogs").iterdir()) == ["0--qlog.zst", "1--qlog.zst"]
    assert json.loads((folder / "files.json").read_text()) == {"qlogs": ["0--qlog.zst", "1--qlog.zst"]}
    assert json.loads((folder / "route.json").read_text())["device_alias"] == "car"
    assert sorted(p.name for p in folder.iterdir()) == [
        ".complete", "files.json", "qlogs", "route.json"]  # geocoding is off in tests


def test_complete_trips_are_skipped(data_dir):
    write_trip(data_dir, make_route(1))
    api = FakeApi([make_route(1)])
    assert sync.sync_once(api)["synced"] == 0
    assert api.files_calls == []


def test_trip_still_uploading_is_resynced(data_dir):
    folder = write_trip(data_dir, make_route(1, segments=2), {"start": "A", "end": "stale"})
    api = FakeApi([make_route(1, segments=3)])  # device uploaded one more qlog

    assert sync.sync_once(api)["synced"] == 1
    assert len(list((folder / "qlogs").iterdir())) == 3
    assert json.loads((folder / "route.json").read_text())["maxqlog"] == 2
    assert not (folder / "locations.json").exists()  # end point moved: re-geocoded


def test_one_broken_trip_does_not_stop_the_others(data_dir):
    broken = make_route(1)["fullname"]
    api = FakeApi([make_route(1), make_route(2)], broken=[broken])
    result = sync.sync_once(api)

    assert result["synced"] == 1
    assert result["failed"] == [f"{broken}: boom"]
    assert not (data_dir / broken.replace("|", "_") / ".complete").exists()


def test_auth_error_aborts_and_is_recorded(data_dir, monkeypatch):
    monkeypatch.setenv("COMMA_JWT", "x.e30.y")
    monkeypatch.setattr(sync, "CommaApi", lambda jwt: FakeApi([], auth_error=True))
    with pytest.raises(AuthError):
        sync.run()
    assert "401" in json.loads((data_dir / ".last_sync.json").read_text())["error"]


def test_run_records_the_result(data_dir, monkeypatch):
    monkeypatch.setenv("COMMA_JWT", "x.e30.y")
    monkeypatch.setattr(sync, "CommaApi", lambda jwt: FakeApi([make_route(1)]))
    assert sync.run()["synced"] == 1
    last = json.loads((data_dir / ".last_sync.json").read_text())
    assert last["synced"] == 1 and last["failed"] == [] and "at" in last


def test_filename_from_signed_url():
    url = "https://commadata2.blob.core.windows.net/x/0123/0000002a--5f1e9c3b7d/3/qlog.zst?se=1&sig=2"
    assert sync.filename_from_url(url, "qlogs", 0) == "3--qlog.zst"


def test_resync_keeps_the_use_tag(data_dir):
    folder = write_trip(data_dir, make_route(1, segments=2))
    (folder / "use.json").write_text('{"use": "business", "reason": "site"}')
    sync.sync_once(FakeApi([make_route(1, segments=3)]))
    assert json.loads((folder / "use.json").read_text())["use"] == "business"
