"""Build rclone command lines and read rclone's change reports."""

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

type Direction = Literal["push", "pull"]
type Mode = Literal["sync", "copy"]


@dataclass(frozen=True)
class Transfer:
    direction: Direction
    mode: Mode
    """`sync` also deletes on the target, `copy` never deletes."""
    local: Path
    remote: str
    filter_file: Path
    max_delete: int | None
    backup_dir: Path | None
    """Where rclone moves target files that it would overwrite or delete."""


# -L: follow symlinked folders, on pull also on the target side.
# --drive-skip-gdocs: Google Docs exist only online. A push would delete them, a pull
# would bring back exported copies that the next push uploads as new files.
# --drive-use-trash: deletions on Drive go to the trash, whatever the remote's config says.
COMMON_FLAGS = ["-L", "--drive-skip-gdocs", "--drive-use-trash"]


def transfer_args(t: Transfer, extra: list[str] | None = None) -> list[str]:
    """rclone arguments for `t`; `extra` flags go before source and target."""
    source, target = (str(t.local), t.remote) if t.direction == "push" else (t.remote, str(t.local))
    args = [t.mode, *COMMON_FLAGS, "--filter-from", str(t.filter_file)]
    if t.max_delete is not None:
        args += ["--max-delete", str(t.max_delete)]
    if t.backup_dir is not None:
        args += ["--backup-dir", str(t.backup_dir)]
    return [*args, *(extra or []), source, target]


def check_args(local: Path, remote: str, filter_file: Path, report: Path) -> list[str]:
    """rclone arguments to compare `local` with `remote` without changing anything."""
    return [
        "check",
        *COMMON_FLAGS,
        "--filter-from",
        str(filter_file),
        *report_flags(report, dry_run=False),
        str(local),
        remote,
    ]


def report_flags(report: Path, *, dry_run: bool) -> list[str]:
    """Write rclone's change report (`= + * - !` per path) to `report`, log only errors."""
    flags = ["--combined", str(report), "--log-level", "ERROR"]
    if dry_run:
        # The report is exact only without high-level retries (rclone sync docs).
        flags += ["--dry-run", "--retries", "1"]
    return flags


@dataclass
class Changes:
    new: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    only_on_target: list[str] = field(default_factory=list)
    """Deleted by `sync`, kept by `copy`."""
    errors: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.new or self.changed or self.only_on_target or self.errors)


_KINDS = {"+": "new", "*": "changed", "-": "only_on_target", "!": "errors"}


def parse_combined(text: str) -> Changes:
    """Read an rclone `--combined` report (`= + * - !` and a path per line)."""
    changes = Changes()
    for line in text.splitlines():
        kind = _KINDS.get(line[:2].strip())
        if kind and line[1:2] == " ":
            getattr(changes, kind).append(line[2:])
    return changes


def run(rclone: str, args: list[str], *, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run([rclone, *args], text=True, capture_output=capture, check=False)
