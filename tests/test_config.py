import json
import stat
import sys

import pytest

from comma_cli import cli, config


def run_cli(monkeypatch, capsys, *argv) -> str:
    monkeypatch.setattr(sys, "argv", ["comma-cli", *argv])
    cli.main()
    return capsys.readouterr().out


def test_data_dir_is_saved_owner_only(tmp_path, monkeypatch, capsys):
    target = tmp_path / "archive"
    out = run_cli(monkeypatch, capsys, "config", "data-dir", str(target))
    assert f"data dir set to {target}" in out
    assert "does not exist yet" in out
    assert json.loads(config.CONFIG_PATH.read_text()) == {"data_dir": str(target)}
    assert stat.S_IMODE(config.CONFIG_PATH.stat().st_mode) == 0o600


def test_saved_data_dir_is_used_and_the_environment_wins(tmp_path, monkeypatch):
    config.save_settings({"data_dir": str(tmp_path / "from-config")})
    assert config.resolve_data_dir(config.load_settings()) == (
        tmp_path / "from-config", str(config.CONFIG_PATH))
    monkeypatch.setenv("COMMA_CLI_DATA_DIR", str(tmp_path / "from-env"))
    assert config.resolve_data_dir(config.load_settings()) == (tmp_path / "from-env", "COMMA_CLI_DATA_DIR")


def test_without_a_setting_the_default_applies(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    assert config.resolve_data_dir({}) == (tmp_path / "share" / "comma-cli", "default")


def test_data_dir_without_a_path_prints_the_current_one(data_dir, monkeypatch, capsys):
    assert run_cli(monkeypatch, capsys, "config", "data-dir").strip() == str(data_dir)


def test_unset_removes_only_data_dir(tmp_path, monkeypatch, capsys):
    config.save_settings({"data_dir": str(tmp_path / "a"), "other": 1})
    out = run_cli(monkeypatch, capsys, "config", "data-dir", "--unset")
    assert "data_dir removed" in out
    assert json.loads(config.CONFIG_PATH.read_text()) == {"other": 1}


def test_a_file_is_not_a_data_dir(tmp_path, monkeypatch, capsys):
    f = tmp_path / "file"
    f.write_text("x")
    with pytest.raises(SystemExit, match="is not a directory"):
        run_cli(monkeypatch, capsys, "config", "data-dir", str(f))
    assert not config.CONFIG_PATH.exists()


def test_the_old_archive_is_not_moved(data_dir, tmp_path, monkeypatch, capsys):
    (data_dir / "some-trip").mkdir()
    out = run_cli(monkeypatch, capsys, "config", "data-dir", str(tmp_path / "elsewhere"))
    assert "is not moved" in out
    assert (data_dir / "some-trip").is_dir()


def test_a_symlink_to_the_same_archive_is_not_a_move(data_dir, tmp_path, monkeypatch, capsys):
    (data_dir / "some-trip").mkdir()
    link = tmp_path.parent / f"{tmp_path.name}-link"
    link.symlink_to(data_dir)
    monkeypatch.setattr(config, "DATA_DIR", link)
    out = run_cli(monkeypatch, capsys, "config", "data-dir", str(data_dir))
    assert "is not moved" not in out


def test_show_names_file_and_source(data_dir, monkeypatch, capsys):
    out = run_cli(monkeypatch, capsys, "config", "show")
    assert f"config file: {config.CONFIG_PATH} (none yet)" in out
    assert f"data dir: {data_dir} (default)" in out


def test_a_broken_config_file_is_reported(monkeypatch):
    config.CONFIG_PATH.parent.mkdir(parents=True)
    config.CONFIG_PATH.write_text("{not json")
    with pytest.raises(SystemExit, match="cannot read"):
        config.load_settings()
