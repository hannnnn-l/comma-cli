from comma_cli import qlog

from .conftest import qlog_bytes


def write_qlogs(folder, *blobs):
    (folder / "qlogs").mkdir(parents=True)
    for i, blob in enumerate(blobs):
        (folder / "qlogs" / f"{i}--qlog.zst").write_bytes(blob)


def test_gps_track_from_all_segments(tmp_path):
    write_qlogs(tmp_path, qlog_bytes(60, start_s=0), qlog_bytes(60, start_s=60))
    points = qlog.gps(tmp_path)
    assert len(points) == 120
    assert points[0]["t"] == 0.0 and points[-1]["t"] == 119.0
    assert set(points[0]) == {"t", "lat", "lng", "speed"}


def test_gps_stats(tmp_path):
    write_qlogs(tmp_path, qlog_bytes(60))
    stats = qlog.gps_stats(qlog.gps(tmp_path))
    assert stats["points"] == 60
    assert stats["max_kmh"] == 36 and stats["moving_avg_kmh"] == 36
    assert stats["km"] == 0.7  # 59 steps of 1e-4 degrees latitude


def test_truncated_and_corrupt_qlogs_keep_what_parsed(tmp_path):
    write_qlogs(tmp_path, qlog_bytes(60, cut=0.5), b"not a qlog")
    assert 0 < len(qlog.gps(tmp_path)) < 60


def test_events_yield_every_logged_type(tmp_path):
    write_qlogs(tmp_path, qlog_bytes(1))
    types = {e.which() for e in qlog.events(tmp_path / "qlogs" / "0--qlog.zst")}
    assert types == {"selfdriveState", "gpsLocationExternal"}
