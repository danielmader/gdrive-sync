"""CLI checks that stop before rclone runs, or use a fake rclone."""

from pathlib import Path

import pytest

from gdrive_sync.cli import main


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    root = tmp_path / "GDrive"
    (root / "Club").mkdir(parents=True)
    config = tmp_path / "config.toml"
    config.write_text(f'local_root = "{root}"\nremote = "{tmp_path / "remote"}"\nrclone = "{tmp_path / "rclone"}"\n')
    monkeypatch.chdir(root)
    monkeypatch.setenv("PWD", str(root))
    return root, config


def fake_rclone(tmp_path: Path, exit_code: int) -> None:
    script = tmp_path / "rclone"
    script.write_text(f"#!/bin/sh\nexit {exit_code}\n")
    script.chmod(0o755)


def test_push_of_a_file_is_refused(env, capsys):
    root, config = env
    (root / "Club" / "a.txt").write_text("x")
    assert main(["--config", str(config), "push", "Club/a.txt"]) == 2
    assert "is not a folder" in capsys.readouterr().err


def test_push_of_a_missing_folder_is_refused(env, capsys):
    _, config = env
    assert main(["--config", str(config), "push", "Nope"]) == 2
    assert "is not a folder" in capsys.readouterr().err


def test_preview_failure_stops_the_transfer(env, tmp_path, capsys):
    _, config = env
    fake_rclone(tmp_path, exit_code=1)
    assert main(["--config", str(config), "push", "Club", "--yes"]) == 2
    assert "rclone failed" in capsys.readouterr().err


def test_unreadable_ignore_file_is_reported(env, tmp_path, capsys):
    root, config = env
    (root / "Club" / ".gdsignore").write_bytes(b"\xff\xfe")
    fake_rclone(tmp_path, exit_code=0)
    assert main(["--config", str(config), "push", "Club", "--yes"]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_unignore_of_a_deleted_file_finds_the_line(env):
    root, config = env
    (root / "Club" / "gone.txt").write_text("x")
    assert main(["--config", str(config), "ignore", "Club/gone.txt"]) == 0
    (root / "Club" / "gone.txt").unlink()
    assert main(["--config", str(config), "unignore", "Club/gone.txt"]) == 0
    assert not (root / "Club" / ".gdsignore").exists()


def test_doctor_names_the_config_file_and_the_settings(env, tmp_path, capsys):
    root, config = env
    fake_rclone(tmp_path, exit_code=0)
    main(["--config", str(config), "doctor"])
    out = capsys.readouterr().out
    assert f"config file {config}" in out
    assert f"local root {root}" in out
    assert f"remote {tmp_path / 'remote'}" in out


@pytest.mark.usefixtures("env")
def test_doctor_says_when_defaults_are_used(tmp_path, capsys, monkeypatch):
    fake_rclone(tmp_path, exit_code=0)
    monkeypatch.setenv("PATH", str(tmp_path))  # the default "rclone" is the fake
    missing = tmp_path / "missing.toml"
    main(["--config", str(missing), "doctor"])
    assert f"config file {missing} (not found, defaults used)" in capsys.readouterr().out
