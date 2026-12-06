from pathlib import Path

import pytest

from gdrive_sync.config import Config, ConfigError, load_config


def test_missing_file_gives_defaults(tmp_path: Path):
    config = load_config(tmp_path / "none.toml", home=Path("/h"))
    assert config == Config(
        local_root=Path("/h/GDrive"),
        remote="gdrive:",
        max_delete=50,
        backup_root=Path("/h/.local/share/gdrive-sync/backup"),
        state_root=Path("/h/.local/state/gdrive-sync"),
        rclone="rclone",
    )


def test_values_override_defaults_and_tilde_expands(tmp_path: Path):
    file = tmp_path / "c.toml"
    file.write_text('local_root = "~/Drive"\nremote = "g:base"\nmax_delete = 0\n')
    config = load_config(file, home=Path("/h"))
    assert config.local_root == Path("/h/Drive")
    assert config.remote == "g:base"
    assert config.max_delete == 0


def test_negative_max_delete_means_no_limit(tmp_path: Path):
    file = tmp_path / "c.toml"
    file.write_text("max_delete = -1\n")
    assert load_config(file, home=Path("/h")).max_delete is None


def test_unknown_key_is_an_error(tmp_path: Path):
    file = tmp_path / "c.toml"
    file.write_text('remot = "x"\n')
    with pytest.raises(ConfigError, match="remot"):
        load_config(file, home=Path("/h"))
