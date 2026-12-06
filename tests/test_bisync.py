import json
from pathlib import Path, PurePosixPath

from gdrive_sync.bisync import BisyncPlan, BisyncState, bisync_args, parse_bisync_log


def log(*messages: str | tuple[str, str]) -> str:
    """rclone --use-json-log lines; a tuple is (msg, object)."""
    lines = []
    for item in messages:
        msg, obj = item if isinstance(item, tuple) else (item, "")
        lines.append(json.dumps({"level": "notice", "msg": msg, "object": obj}))
    lines.append("not json")
    return "\n".join(lines) + "\n"


# Messages as rclone 1.76 bisync writes them (padding included).
def test_changes_on_each_side_and_conflicts():
    text = log(
        "- Path1             File changed: size (larger), time (newer)   - conf.txt",
        "- Path1             File is new                                 - new-a.txt",
        "- Path1             File was deleted                            - gone - local.txt",
        "- Path2             File changed: size (larger), time (newer)   - conf.txt",
        "- Path2             File was deleted                            - del.txt",
        "- Path2             File is new                                 - dir/new-b.txt",
        "- WARNING           New or changed in both paths                - conf.txt",
        ("Skipped rename as --dry-run is set", "conf.txt"),
        "- Path1             Queue copy to Path2                         - b/new-a.txt",
    )
    assert parse_bisync_log(text) == BisyncPlan(
        local_new=["new-a.txt"],
        local_deleted=["gone - local.txt"],
        drive_new=["dir/new-b.txt"],
        drive_deleted=["del.txt"],
        conflicts=["conf.txt"],
    )


def test_resync_copies_are_sorted_by_direction():
    text = log(
        "- Path2             Resync is copying files to                  - Path1",
        ("Skipped copy as --dry-run is set (size 2)", "from-drive.txt"),
        "- Path1             Resync is copying files to                  - Path2",
        ("Skipped copy as --dry-run is set (size 2)", "top.txt"),
        ("Skipped copy as --dry-run is set (size 2)", "link/sub/x.txt"),
        ("Skipped set directory modification time as --dry-run is set", "link"),
    )
    plan = parse_bisync_log(text)
    assert plan.resync_to_local == ["from-drive.txt"]
    assert plan.resync_to_drive == ["top.txt", "link/sub/x.txt"]


def test_deleted_on_both_sides_means_newly_excluded_not_deleted():
    text = log(
        "- Path1             File was deleted                            - x.tmp",
        "- Path1             File was deleted                            - gone.txt",
        "- Path2             File was deleted                            - x.tmp",
    )
    plan = parse_bisync_log(text)
    assert plan.excluded_now == ["x.tmp"]
    assert plan.local_deleted == ["gone.txt"]
    assert plan.drive_deleted == []
    assert plan.deletions == 1


def test_deleted_on_one_side_but_changed_on_the_other_is_restored_not_deleted():
    text = log(
        "- Path1             File was deleted                            - n1",
        "- Path2             File changed: size (larger)                 - n1",
        "- Path2             File was deleted                            - n2",
        "- Path1             File is new                                 - n2",
    )
    plan = parse_bisync_log(text)
    assert plan.local_deleted == plan.drive_deleted == []
    assert plan.drive_changed == ["n1"]
    assert plan.local_new == ["n2"]
    assert plan.deletions == 0


def test_a_conflict_is_listed_only_as_conflict():
    text = log(
        "- Path1             File is new                                 - n.txt",
        "- Path2             File is new                                 - n.txt",
        "- WARNING           New or changed in both paths                - n.txt",
    )
    plan = parse_bisync_log(text)
    assert plan.conflicts == ["n.txt"]
    assert plan.local_new == plan.drive_new == []


def test_plan_counts_deletions_and_emptiness():
    assert BisyncPlan().empty
    plan = BisyncPlan(local_deleted=["a"], drive_deleted=["b", "c"])
    assert plan.deletions == 3
    assert not plan.empty


def test_errors_are_collected():
    line = json.dumps({"level": "error", "msg": "Bisync critical error: all files were changed"})
    assert parse_bisync_log(line + "\n").errors == ["Bisync critical error: all files were changed"]


def test_needs_resync_message():
    text = log("Bisync aborted. Must run --resync to recover.")
    assert parse_bisync_log(text).must_resync


# --- arguments ---------------------------------------------------------------


def test_bisync_args():
    args = bisync_args(
        local=Path("/g/Club"),
        remote="gdrive:Club",
        filter_file=Path("/s/filters.txt"),
        workdir=Path("/s/work"),
        backup_dir=Path("/b/2026"),
        resync=False,
        extra=["--dry-run"],
    )
    assert args[0] == "bisync"
    assert args[-2:] == ["/g/Club", "gdrive:Club"]
    assert {"-L", "--drive-skip-gdocs", "--drive-use-trash", "--resilient", "--recover", "--dry-run"} <= set(args)
    assert args[args.index("--filter-from") + 1] == "/s/filters.txt"
    assert args[args.index("--workdir") + 1] == "/s/work"
    assert args[args.index("--backup-dir1") + 1] == "/b/2026"
    assert "--resync" not in args
    assert "--force" in bisync_args(Path("/g"), "r:", Path("/f"), Path("/w"), None, resync=False, force=True)
    resync = bisync_args(Path("/g"), "r:", Path("/f"), Path("/w"), None, resync=True)
    assert "--resync" in resync
    assert resync[resync.index("--resync-mode") + 1] == "newer"


# --- state per folder --------------------------------------------------------

LOCAL = Path("/g/Club/sub")
REMOTE = "gdrive:Club/sub"


def after_a_run(state: BisyncState) -> None:
    """What a successful run leaves: rclone's listings and the saved paths."""
    state.workdir.mkdir(parents=True, exist_ok=True)
    (state.workdir / "a..b.path1.lst").write_text("")
    state.save(LOCAL, REMOTE)


def test_first_run_needs_resync_and_folder_is_not_enabled(tmp_path: Path):
    state = BisyncState(tmp_path, PurePosixPath("Club/sub"))
    assert state.resync_reason(LOCAL, REMOTE) == "first run for this folder"
    assert BisyncState.enabled(tmp_path) == []


def test_after_a_run_no_resync_and_folder_is_enabled(tmp_path: Path):
    state = BisyncState(tmp_path, PurePosixPath("Club/sub"))
    after_a_run(state)
    assert state.resync_reason(LOCAL, REMOTE) is None
    assert BisyncState.enabled(tmp_path) == [PurePosixPath("Club/sub")]


def test_failed_run_without_listings_needs_resync(tmp_path: Path):
    state = BisyncState(tmp_path, PurePosixPath("Club"))
    after_a_run(state)
    for listing in state.workdir.glob("*.lst"):
        listing.unlink()
    assert state.resync_reason(LOCAL, REMOTE) == "the last run failed and rclone dropped its state"


def test_changed_remote_needs_resync_and_drops_old_listings(tmp_path: Path):
    state = BisyncState(tmp_path, PurePosixPath("Club"))
    after_a_run(state)
    assert state.resync_reason(LOCAL, "other:Club") == "the local folder or the Drive folder changed"
    state.prepare(LOCAL, "other:Club")
    assert not any(state.workdir.glob("*.lst"))


def test_forget_removes_the_folder(tmp_path: Path):
    state = BisyncState(tmp_path, PurePosixPath("Club"))
    after_a_run(state)
    assert state.forget()
    assert BisyncState.enabled(tmp_path) == []
    assert not state.forget()


def test_folder_names_with_odd_characters_round_trip(tmp_path: Path):
    rel = PurePosixPath("Bücher+Hefte/a b%c")
    after_a_run(BisyncState(tmp_path, rel))
    assert BisyncState.enabled(tmp_path) == [rel]
