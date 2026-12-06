"""`gds`: push and pull folders of the sync root with Google Drive through rclone."""

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from gdrive_sync.bisync import BisyncPlan, BisyncState, bisync_args, parse_bisync_log
from gdrive_sync.config import CONFIG_PATH, Config, ConfigError, load_config
from gdrive_sync.ignorefiles import (
    IGNORE_FILE,
    IgnoreFileError,
    add_line,
    entry_for,
    filter_text,
    find_ignore_files,
    remove_line,
    rules_for_target,
)
from gdrive_sync.paths import GdsPathError, Target, remote_path, resolve_target
from gdrive_sync.rclone import Changes, Transfer, check_args, parse_combined, report_flags, run, transfer_args
from gdrive_sync.report import describe, describe_bisync, labels_for

LIST_LIMIT = 40


class GdsError(Exception):
    pass


def logical_cwd() -> Path:
    """`$PWD` keeps the path through symlinks; use it when it is the real working folder."""
    pwd = os.environ.get("PWD")
    if pwd and os.path.isdir(pwd) and os.path.samefile(pwd, os.getcwd()):
        return Path(pwd)
    return Path.cwd()


@contextmanager
def workdir() -> Generator[Path]:
    with tempfile.TemporaryDirectory(prefix="gds-") as tmp:
        yield Path(tmp)


def filter_for(config: Config, target: Target) -> str:
    return filter_text(rules_for_target(find_ignore_files(config.local_root, target.rel), target.rel))


def write_filter(config: Config, target: Target, folder: Path) -> Path:
    path = folder / "filter.txt"
    path.write_text(filter_for(config, target), encoding="utf-8")
    return path


def new_backup_dir(config: Config) -> Path:
    return config.backup_root / datetime.now().strftime("%Y-%m-%dT%H%M%S")


def run_report(config: Config, args: list[str], report: Path, ok_codes: tuple[int, ...] = (0,)) -> Changes:
    """Run rclone and read the `--combined` report that `args` asks for.

    rclone's log is shown only when the run fails: `check` logs every difference as an error.
    """
    result = run(config.rclone, args, capture=True)
    text = report.read_text(encoding="utf-8") if report.exists() else ""
    if result.returncode not in ok_codes or (result.returncode and not text):
        print(result.stderr, end="", file=sys.stderr)
        raise GdsError(f"rclone failed (exit code {result.returncode})")
    return parse_combined(text)


def confirm(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes", "j", "ja")
    except EOFError:
        return False


def cmd_transfer(config: Config, opts: argparse.Namespace) -> int:
    direction = opts.command
    target = resolve_target(config.local_root, logical_cwd(), opts.path)
    if not target.local.is_dir() and (direction == "push" or target.local.exists()):
        raise GdsError(f"{target.local} is not a folder; gds pushes and pulls whole folders")
    mode = "copy" if opts.copy else "sync"
    if mode == "sync" and not target.rel.parts and not opts.force:
        raise GdsError(
            "a sync of the whole root deletes everything that exists on one side only; "
            "use --copy, or --force if you mean it"
        )
    backup_dir = None
    if direction == "pull":
        backup_dir = new_backup_dir(config)
    remote = remote_path(config.remote, target.rel)
    arrow = "->" if direction == "push" else "<-"
    print(f"{direction} ({mode}): {target.local} {arrow} {remote}")
    with workdir() as tmp:
        job = Transfer(
            direction=direction,
            mode=mode,
            local=target.local,
            remote=remote,
            filter_file=write_filter(config, target, tmp),
            max_delete=None if opts.force else config.max_delete,
            backup_dir=backup_dir,
        )
        report = tmp / "preview.txt"
        changes = run_report(config, transfer_args(job, report_flags(report, dry_run=True)), report)
        if changes.empty:
            print("Nothing to do.")
            return 0
        print("\n".join(describe(changes, labels_for(direction, mode), LIST_LIMIT)))
        deletes = len(changes.only_on_target) if mode == "sync" else 0
        if job.max_delete is not None and deletes > job.max_delete:
            raise GdsError(
                f"{deletes} files would be deleted, the limit is {job.max_delete} "
                "(max_delete in the config). Check the list, then use --force or --copy."
            )
        if not (opts.yes or confirm("Go on?")):
            print("Stopped, nothing changed.")
            return 1
        code = run(config.rclone, transfer_args(job, ["--progress"])).returncode
    if backup_dir is not None and backup_dir.exists():
        print(f"Overwritten or deleted local files are in {backup_dir}")
    return code


def cmd_diff(config: Config, opts: argparse.Namespace) -> int:
    target = resolve_target(config.local_root, logical_cwd(), opts.path)
    remote = remote_path(config.remote, target.rel)
    print(f"diff: {target.local} <-> {remote}")
    with workdir() as tmp:
        report = tmp / "check.txt"
        args = check_args(target.local, remote, write_filter(config, target, tmp), report)
        # rclone check exits with 1 when it finds differences.
        changes = run_report(config, args, report, ok_codes=(0, 1))
    if changes.empty:
        print("No differences.")
        return 0
    print("\n".join(describe(changes, labels_for("diff"), LIST_LIMIT)))
    return 1


def ignore_entries(config: Config, arg: str) -> list[tuple[Path, str]]:
    """Candidate `.gdsignore` files and lines for `arg`, the most likely first.

    An existing path gives the anchored line in the file of its folder. Otherwise `arg` is a
    pattern for the current folder, or a path that is gone since 'gds ignore' wrote its line.
    """
    cwd = logical_cwd()
    path = Path(os.path.normpath(cwd / arg))
    in_folder = resolve_target(config.local_root, path.parent, None).local / IGNORE_FILE
    if os.path.lexists(path):
        return [(in_folder, entry_for(path.name, is_dir=path.is_dir()))]
    here = resolve_target(config.local_root, cwd, None).local / IGNORE_FILE
    return [
        (here, arg),
        (in_folder, entry_for(path.name, is_dir=False)),
        (in_folder, entry_for(path.name, is_dir=True)),
    ]


def read_text(file: Path) -> str:
    return file.read_text(encoding="utf-8") if file.exists() else ""


def cmd_ignore(config: Config, opts: argparse.Namespace) -> int:
    for arg in opts.items:
        file, line = ignore_entries(config, arg)[0]
        file.write_text(add_line(read_text(file), line), encoding="utf-8")
        print(f"{file}: {line}")
    return 0


def cmd_unignore(config: Config, opts: argparse.Namespace) -> int:
    code = 0
    for arg in opts.items:
        for file, line in ignore_entries(config, arg):
            new_text, removed = remove_line(read_text(file), line)
            if removed:
                if new_text:
                    file.write_text(new_text, encoding="utf-8")
                else:
                    file.unlink()
                print(f"{file}: removed {line}")
                break
        else:
            print(f"No line for '{arg}' found. See 'gds ignored' for the rule that matches.")
            code = 1
    return code


def cmd_ignored(config: Config, opts: argparse.Namespace) -> int:
    target = resolve_target(config.local_root, logical_cwd(), opts.path)
    rules = rules_for_target(find_ignore_files(config.local_root, target.rel), target.rel)
    print(f"Rules for {target.local} (first match wins; hidden paths are always excluded):")
    for rule in rules:
        print(f"  {rule.action} {rule.pattern:40}  from {rule.source}")
    with workdir() as tmp:
        filters = write_filter(config, target, tmp)
        listing = ["lsf", "-R", "-L", "--files-only"]
        everything = run(config.rclone, [*listing, str(target.local)], capture=True)
        kept = run(config.rclone, [*listing, "--filter-from", str(filters), str(target.local)], capture=True)
    if everything.returncode or kept.returncode:
        raise GdsError((everything.stderr or kept.stderr).strip())
    excluded = sorted(set(everything.stdout.splitlines()) - set(kept.stdout.splitlines()))
    hidden = [path for path in excluded if any(part.startswith(".") for part in path.split("/"))]
    excluded = sorted(set(excluded) - set(hidden))
    print(f"Hidden files, always excluded: {len(hidden)}")
    print(f"Excluded local files ({len(excluded)}):")
    print("\n".join(f"  {path}" for path in excluded[:LIST_LIMIT]))
    if len(excluded) > LIST_LIMIT:
        print(f"  ... and {len(excluded) - LIST_LIMIT} more")
    return 0


def cmd_doctor(config: Config, opts: argparse.Namespace) -> int:
    ok = True

    def report(good: bool, text: str) -> None:
        nonlocal ok
        ok = ok and good
        print(f"[{'ok' if good else 'FAIL'}] {text}")

    try:
        version = run(config.rclone, ["version"], capture=True)
    except FileNotFoundError:
        report(False, f"rclone not found ({config.rclone}); install it: sudo zypper install rclone")
        return 1
    report(version.returncode == 0, version.stdout.splitlines()[0] if version.stdout else "rclone version")
    found = "" if opts.config.is_file() else " (not found, defaults used)"
    report(True, f"config file {opts.config}{found}")
    report(config.local_root.is_dir(), f"local root {config.local_root}")
    report(True, f"remote {config.remote}")
    name = config.remote.split(":", 1)[0]
    dump = run(config.rclone, ["config", "dump"], capture=True)
    # The dump holds the login token; only the presence of keys is read, nothing is printed.
    section = json.loads(dump.stdout or "{}").get(name) if dump.returncode == 0 else None
    report(section is not None, f"rclone remote '{name}:' exists")
    if section is None:
        return 1
    report(section.get("type") == "drive", f"remote '{name}:' is a Google Drive remote")
    report(bool(section.get("client_id")), "remote uses an own client_id (rclone's shared one is retired in 2026)")
    about = run(config.rclone, ["about", f"{name}:"], capture=True)
    report(about.returncode == 0, "Drive answers (rclone about)")
    if about.returncode == 0:
        print(about.stdout.rstrip())
    return 0 if ok else 1


def cmd_bisync(config: Config, opts: argparse.Namespace) -> int:
    if opts.list:
        for rel in BisyncState.enabled(config.state_root):
            print(config.local_root / rel)
        return 0
    cwd = logical_cwd()
    if opts.path is None and not opts.forget and Path(os.path.normpath(cwd)) == config.local_root:
        return bisync_all(config, opts)
    return bisync_folder(config, opts, cwd / opts.path if opts.path else cwd)


def bisync_all(config: Config, opts: argparse.Namespace) -> int:
    """Every folder that uses bisync; an error in one folder does not stop the others."""
    if opts.force or opts.resync:
        raise GdsError("--force and --resync need a folder; they are not for all folders at once")
    folders = BisyncState.enabled(config.state_root)
    if not folders:
        raise GdsError("no folder uses bisync yet; start with 'gds bisync <folder>'")
    code = 0
    for rel in folders:
        try:
            code = max(code, bisync_folder(config, opts, config.local_root / rel))
        except (GdsError, GdsPathError, IgnoreFileError) as error:
            print(f"gds: {error}", file=sys.stderr)
            code = 2
        print()
    return code


def bisync_folder(config: Config, opts: argparse.Namespace, path: Path) -> int:
    target = resolve_target(config.local_root, path.parent, path.name) if path.name else None
    if target is None or not target.rel.parts:
        raise GdsError("bisync works on chosen folders, not on the whole root")
    state = BisyncState(config.state_root, target.rel)
    if opts.forget:
        if not state.forget():
            print(f"{target.local} does not use bisync; nothing to forget.")
            return 1
        print(f"{target.local}: bisync state removed; the files stay as they are.")
        return 0
    if not target.local.is_dir():
        raise GdsError(f"{target.local} is not a folder")
    for other in BisyncState.enabled(config.state_root):
        if other != target.rel and (other.is_relative_to(target.rel) or target.rel.is_relative_to(other)):
            raise GdsError(
                f"{config.local_root / other} already uses bisync; nested folders are not supported"
                " (stop one with --forget)"
            )
    remote = remote_path(config.remote, target.rel)
    print(f"bisync: {target.local} <-> {remote}")
    reason = "you asked for it (--resync)" if opts.resync else state.resync_reason(target.local, remote)
    if reason:
        print(
            f"Resync, {reason}: this run copies both ways and deletes nothing.\n"
            "Where a file differs on the two sides, the newer one wins."
        )
    if run(config.rclone, ["lsf", "--max-depth", "1", remote], capture=True).returncode == 3:
        # rclone exit code 3: directory not found. bisync needs both folders.
        if not (opts.yes or confirm(f"{remote} does not exist. Create the empty folder?")):
            print("Stopped, nothing changed.")
            return 1
        if run(config.rclone, ["mkdir", remote]).returncode != 0:
            raise GdsError(f"cannot create {remote}")
    # Backups of each folder in their own subfolder: rclone stores them relative to the folder.
    backup_dir = new_backup_dir(config) / target.rel
    state.prepare(target.local, remote)
    with workdir() as tmp:
        filters = write_filter(config, target, tmp)

        def args(extra: list[str]) -> list[str]:
            resync = reason is not None
            return bisync_args(target.local, remote, filters, state.workdir, backup_dir, resync, extra, opts.force)

        dry = run(config.rclone, args(["--dry-run", "--color", "NEVER", "--use-json-log"]), capture=True)
        plan = parse_bisync_log(dry.stderr)
        if dry.returncode != 0:
            raise bisync_failure(plan, dry.stderr, dry.returncode)
        if plan.empty and reason is None:
            print("Nothing to do.")
            return 0
        print("\n".join(describe_bisync(plan, LIST_LIMIT)) or "No files to copy.")
        if config.max_delete is not None and plan.deletions > config.max_delete and not opts.force:
            raise GdsError(
                f"{plan.deletions} files would be deleted, the limit is {config.max_delete} "
                "(max_delete in the config). Check the list, then use --force."
            )
        if not (opts.yes or confirm("Go on?")):
            print("Stopped, nothing changed.")
            return 1
        code = run(config.rclone, args(["-q"])).returncode
    if code == 0:
        state.save(target.local, remote)
        print("Done.")
    if backup_dir.exists():
        print(f"Overwritten or deleted local files are in {backup_dir}")
    return code


def bisync_failure(plan: BisyncPlan, stderr: str, code: int) -> GdsError:
    print("\n".join(plan.errors) or stderr, file=sys.stderr)
    if any("all files were changed" in e or "too many deletes" in e for e in plan.errors):
        return GdsError("rclone stopped for safety (see above); check the folder, then use --force")
    if plan.must_resync:
        return GdsError("rclone asks for a resync; run 'gds bisync --resync' for this folder")
    return GdsError(f"rclone failed (exit code {code})")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gds", description=__doc__)
    parser.add_argument("--config", type=Path, default=None, help=f"config file (default {CONFIG_PATH})")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("push", "upload a folder to Drive"), ("pull", "download a folder from Drive")):
        sub = commands.add_parser(name, help=text, description=text)
        sub.add_argument("path", nargs="?", help="folder or file (default: current folder)")
        sub.add_argument("--copy", action="store_true", help="never delete, only add and update")
        sub.add_argument("-y", "--yes", action="store_true", help="do not ask before the transfer")
        sub.add_argument("--force", action="store_true", help="no limit on deletions; allow a sync of the root")
        sub.set_defaults(func=cmd_transfer)
    sub = commands.add_parser("diff", help="compare a folder with Drive (reads all files)")
    sub.add_argument("path", nargs="?")
    sub.set_defaults(func=cmd_diff)
    sub = commands.add_parser("ignore", help=f"exclude paths or patterns via {IGNORE_FILE}")
    sub.add_argument("items", nargs="+", help="existing path, or a pattern for the current folder")
    sub.set_defaults(func=cmd_ignore)
    sub = commands.add_parser("unignore", help="remove a line that 'gds ignore' added")
    sub.add_argument("items", nargs="+")
    sub.set_defaults(func=cmd_unignore)
    sub = commands.add_parser("ignored", help="show the rules and the excluded local files")
    sub.add_argument("path", nargs="?")
    sub.set_defaults(func=cmd_ignored)
    text = "two-way sync of a chosen folder; without a folder, in the root: all folders that use bisync"
    sub = commands.add_parser("bisync", help=text, description=text)
    sub.add_argument("path", nargs="?", help="folder (default: the current folder)")
    sub.add_argument("-y", "--yes", action="store_true", help="do not ask before the sync")
    sub.add_argument("--force", action="store_true", help="no limit on deletions")
    sub.add_argument("--resync", action="store_true", help="copy both ways without deleting, then start anew")
    sub.add_argument("--list", action="store_true", help="list the folders that use bisync")
    sub.add_argument("--forget", action="store_true", help="stop using bisync for the folder")
    sub.set_defaults(func=cmd_bisync)
    sub = commands.add_parser("doctor", help="check rclone and the Drive remote")
    sub.set_defaults(func=cmd_doctor)
    return parser


def main(argv: list[str] | None = None) -> int:
    opts = build_parser().parse_args(argv)
    opts.config = (opts.config or CONFIG_PATH).expanduser()
    try:
        config = load_config(opts.config, home=Path.home())
        return opts.func(config, opts)
    except (GdsError, GdsPathError, ConfigError, IgnoreFileError) as error:
        print(f"gds: {error}", file=sys.stderr)
        return 2
    except FileNotFoundError as error:
        print(f"gds: {error.filename} not found. Install rclone: sudo zypper install rclone", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
