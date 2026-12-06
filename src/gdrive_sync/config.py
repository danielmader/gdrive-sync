"""Settings from `~/.config/gdrive-sync/config.toml`; every key is optional."""

import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

CONFIG_PATH = Path("~/.config/gdrive-sync/config.toml")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    local_root: Path
    """Local folder that mirrors the remote."""
    remote: str
    """rclone remote, `name:` or `name:folder`."""
    max_delete: int | None
    """Stop when a transfer would delete more files; a negative value in the file means no limit."""
    backup_root: Path
    """Local files that a pull overwrites or deletes are moved below this folder."""
    state_root: Path
    """bisync keeps rclone's listings and the last filter rules of each folder below this folder."""
    rclone: str


def load_config(path: Path, home: Path) -> Config:
    values: dict[str, object] = {
        "local_root": "~/GDrive",
        "remote": "gdrive:",
        "max_delete": 50,
        "backup_root": "~/.local/share/gdrive-sync/backup",
        "state_root": "~/.local/state/gdrive-sync",
        "rclone": "rclone",
    }
    if path.is_file():
        with path.open("rb") as file:
            given = tomllib.load(file)
        unknown = set(given) - {f.name for f in fields(Config)}
        if unknown:
            raise ConfigError(f"{path}: unknown keys {sorted(unknown)}")
        values |= given
    max_delete = values["max_delete"]
    if not isinstance(max_delete, int):
        raise ConfigError(f"{path}: max_delete must be an integer")
    return Config(
        local_root=_expand(values["local_root"], home),
        remote=str(values["remote"]),
        max_delete=max_delete if max_delete >= 0 else None,
        backup_root=_expand(values["backup_root"], home),
        state_root=_expand(values["state_root"], home),
        rclone=str(values["rclone"]),
    )


def _expand(value: object, home: Path) -> Path:
    text = str(value)
    return home / text[2:] if text.startswith("~/") else Path(text)
