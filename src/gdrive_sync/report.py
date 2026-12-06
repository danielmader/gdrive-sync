"""Show a change list in words that fit the command."""

from dataclasses import dataclass
from typing import Literal

from gdrive_sync.rclone import Changes, Mode

type Action = Literal["push", "pull", "diff"]


@dataclass(frozen=True)
class Labels:
    new: str
    changed: str
    only_on_target: str
    errors: str = "error"


def labels_for(action: Action, mode: Mode = "sync") -> Labels:
    if action == "diff":
        return Labels(new="only local", changed="different", only_on_target="only on Drive")
    verb = "upload" if action == "push" else "download"
    if mode == "copy":
        kept = "only on Drive, kept" if action == "push" else "only local, kept"
    elif action == "push":
        kept = "delete on Drive (goes to the Drive trash)"
    else:
        kept = "delete locally (moved to the backup folder)"
    return Labels(new=f"{verb}, new", changed=f"{verb}, changed", only_on_target=kept)


def describe(changes: Changes, labels: Labels, limit: int) -> list[str]:
    lines: list[str] = []
    groups = [
        (labels.new, changes.new),
        (labels.changed, changes.changed),
        (labels.only_on_target, changes.only_on_target),
        (labels.errors, changes.errors),
    ]
    for label, paths in groups:
        if not paths:
            continue
        lines.append(f"{label} ({len(paths)}):")
        lines += [f"  {path}" for path in paths[:limit]]
        if len(paths) > limit:
            lines.append(f"  ... and {len(paths) - limit} more")
    return lines
