"""Map a local path below the sync root to its path on the Drive remote."""

import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


class GdsPathError(ValueError):
    """The path cannot be synced (outside the root, or hidden)."""


@dataclass(frozen=True)
class Target:
    rel: PurePosixPath
    """Path relative to the sync root; `.` for the root itself."""
    local: Path
    """Logical local path (through the symlinks of the root), as rclone gets it."""


def resolve_target(root: Path, cwd: Path, arg: str | None) -> Target:
    """Return the sync target for `arg` (or `cwd` without `arg`).

    `cwd` may be the logical path (`$PWD`, through a symlink in the root) or the
    physical one (`os.getcwd()`, inside the symlink target); both map to the same target.
    """
    joined = cwd / arg if arg else cwd
    path = Path(os.path.normpath(joined))
    if arg and ".." in Path(arg).parts and os.path.realpath(path) != os.path.realpath(joined):
        raise GdsPathError(f"'{arg}' goes up from a symlinked folder, so it is ambiguous; use a path without '..'")
    rel = _relative_to_root(root, path)
    if rel is None:
        raise GdsPathError(f"{path} is not below {root}")
    if any(part.startswith(".") for part in rel.parts):
        raise GdsPathError(f"{path} is hidden; hidden paths are never synced")
    return Target(rel=rel, local=root / rel if rel.parts else root)


def _relative_to_root(root: Path, path: Path) -> PurePosixPath | None:
    if path.is_relative_to(root):
        return PurePosixPath(path.relative_to(root).as_posix())
    physical = path.resolve()
    if physical.is_relative_to(root.resolve()):
        return PurePosixPath(physical.relative_to(root.resolve()).as_posix())
    for entry in root.iterdir():
        if entry.is_symlink() and physical.is_relative_to(entry.resolve()):
            return PurePosixPath(entry.name, physical.relative_to(entry.resolve()).as_posix())
    return None


def remote_path(remote: str, rel: PurePosixPath) -> str:
    """Join the rclone remote (`name:` or `name:base`) and a relative path."""
    base = remote.rstrip("/")
    if not rel.parts:
        return base
    separator = "" if base.endswith(":") else "/"
    return f"{base}{separator}{rel.as_posix()}"
