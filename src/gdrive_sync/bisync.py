"""Two-way sync of chosen folders with `rclone bisync`.

bisync compares each side with the listings of its last run, so each folder keeps rclone's
listings (`--workdir`) and the paths they belong to. Without listings (first run, failed run,
other paths) only a `--resync` can start anew; it copies both ways and deletes nothing.
A folder takes part in bisync once a run has saved its paths; `forget` takes it out again.

A new exclude rule does not need a resync: rclone 1.76 sees the newly excluded file as
deleted on both sides and deletes nothing (tested with `--filter-from`, 2026-12-06).
"""

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote

from gdrive_sync.rclone import COMMON_FLAGS

PATHS = "paths.txt"

_LINE = re.compile(r"^- (Path1|Path2|WARNING)\s+(.+?)\s+- (.*)$")


@dataclass
class BisyncPlan:
    """What a bisync run would do, read from its dry-run log. Path1 is local, Path2 is Drive."""

    local_new: list[str] = field(default_factory=list)
    local_changed: list[str] = field(default_factory=list)
    local_deleted: list[str] = field(default_factory=list)
    drive_new: list[str] = field(default_factory=list)
    drive_changed: list[str] = field(default_factory=list)
    drive_deleted: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    resync_to_drive: list[str] = field(default_factory=list)
    resync_to_local: list[str] = field(default_factory=list)
    excluded_now: list[str] = field(default_factory=list)
    """Seen as deleted on both sides: excluded by a new rule, or deleted on both sides. Stays as it is."""
    must_resync: bool = False
    errors: list[str] = field(default_factory=list)

    @property
    def deletions(self) -> int:
        return len(self.local_deleted) + len(self.drive_deleted)

    @property
    def empty(self) -> bool:
        changes = [v for k, v in vars(self).items() if isinstance(v, list) and k != "errors"]
        return not any(changes) and not self.must_resync


_CHANGES = {
    ("Path1", "File is new"): "local_new",
    ("Path1", "File changed"): "local_changed",
    ("Path1", "File was deleted"): "local_deleted",
    ("Path2", "File is new"): "drive_new",
    ("Path2", "File changed"): "drive_changed",
    ("Path2", "File was deleted"): "drive_deleted",
    ("WARNING", "New or changed in both paths"): "conflicts",
}


def parse_bisync_log(text: str) -> BisyncPlan:
    """Read the `--use-json-log` output of `rclone bisync --dry-run`."""
    plan = BisyncPlan()
    resync_target: list[str] | None = None
    for raw in text.splitlines():
        try:
            entry = json.loads(raw)
        except json.JSONDecodeError:
            continue
        msg = str(entry.get("msg", ""))
        if entry.get("level") in ("error", "critical"):
            plan.errors.append(msg)
        if "Must run --resync" in msg:
            plan.must_resync = True
        match = _LINE.match(msg)
        if match:
            side, action, name = match.groups()
            if action == "Resync is copying files to":
                resync_target = plan.resync_to_drive if side == "Path1" else plan.resync_to_local
                continue
            for (want_side, prefix), attr in _CHANGES.items():
                if side == want_side and action.startswith(prefix):
                    getattr(plan, attr).append(name)
        elif resync_target is not None and msg.startswith("Skipped copy as --dry-run"):
            resync_target.append(str(entry.get("object", "")))
    _settle(plan)
    return plan


def _settle(plan: BisyncPlan) -> None:
    """List each file once, under what the run does with it."""
    both_deleted = set(plan.local_deleted) & set(plan.drive_deleted)
    plan.excluded_now = [name for name in plan.local_deleted if name in both_deleted]
    conflicts = set(plan.conflicts)
    for attr in ("local_new", "local_changed", "drive_new", "drive_changed", "local_deleted", "drive_deleted"):
        drop = conflicts | both_deleted
        setattr(plan, attr, [name for name in getattr(plan, attr) if name not in drop])
    # Deleted on one side but new or changed on the other: rclone copies the file back.
    restored_locally = set(plan.drive_new) | set(plan.drive_changed)
    restored_on_drive = set(plan.local_new) | set(plan.local_changed)
    plan.local_deleted = [name for name in plan.local_deleted if name not in restored_locally]
    plan.drive_deleted = [name for name in plan.drive_deleted if name not in restored_on_drive]


def bisync_args(
    local: Path,
    remote: str,
    filter_file: Path,
    workdir: Path,
    backup_dir: Path | None,
    resync: bool,
    extra: list[str] | None = None,
    force: bool = False,
) -> list[str]:
    args = ["bisync", *COMMON_FLAGS, "--filter-from", str(filter_file), "--workdir", str(workdir)]
    # --resilient and --recover let the next run continue after an interruption without a resync.
    args += ["--resilient", "--recover"]
    if backup_dir is not None:
        args += ["--backup-dir1", str(backup_dir)]
    if force:
        # Lifts bisync's own stops: all files changed, more than half of the files deleted.
        args.append("--force")
    if resync:
        # rclone's default resync lets the local side win; the newer file is the safer choice.
        args += ["--resync", "--resync-mode", "newer"]
    return [*args, *(extra or []), str(local), remote]


class BisyncState:
    """Saved state of one folder below `<state_root>/bisync/`."""

    def __init__(self, state_root: Path, rel: PurePosixPath) -> None:
        self.rel = rel
        self.folder = state_root / "bisync" / quote(rel.as_posix(), safe="")
        self.workdir = self.folder / "work"

    def _paths(self, local: Path, remote: str) -> str:
        return f"{local}\n{remote}\n"

    def resync_reason(self, local: Path, remote: str) -> str | None:
        """Why the next run must be a resync, or None."""
        saved = self.folder / PATHS
        if not saved.is_file():
            return "first run for this folder"
        if saved.read_text(encoding="utf-8") != self._paths(local, remote):
            return "the local folder or the Drive folder changed"
        if not (self.workdir.is_dir() and any(self.workdir.glob("*.lst"))):
            return "the last run failed and rclone dropped its state"
        return None

    def prepare(self, local: Path, remote: str) -> None:
        """Drop listings of other paths before a run; they belong to another folder pair."""
        saved = self.folder / PATHS
        if saved.is_file() and saved.read_text(encoding="utf-8") != self._paths(local, remote):
            shutil.rmtree(self.workdir, ignore_errors=True)
        self.workdir.mkdir(parents=True, exist_ok=True)

    def save(self, local: Path, remote: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / PATHS).write_text(self._paths(local, remote), encoding="utf-8")

    def forget(self) -> bool:
        """Remove the state; False when there was none."""
        if not self.folder.is_dir():
            return False
        shutil.rmtree(self.folder)
        return True

    @staticmethod
    def enabled(state_root: Path) -> list[PurePosixPath]:
        base = state_root / "bisync"
        if not base.is_dir():
            return []
        return sorted(PurePosixPath(unquote(d.name)) for d in base.iterdir() if (d / PATHS).is_file())
