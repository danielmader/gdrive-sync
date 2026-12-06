from pathlib import Path

from gdrive_sync.rclone import (
    Changes,
    Transfer,
    check_args,
    parse_combined,
    report_flags,
    transfer_args,
)

LOCAL = Path("/home/u/GDrive/Projects")
FILTER = Path("/tmp/f.txt")


def make(**overrides) -> Transfer:
    values = {
        "direction": "push",
        "mode": "sync",
        "local": LOCAL,
        "remote": "gdrive:Projects",
        "filter_file": FILTER,
        "max_delete": 50,
        "backup_dir": None,
    }
    values.update(overrides)
    return Transfer(**values)


def test_push_goes_from_local_to_remote_following_symlinks():
    args = transfer_args(make())
    assert args[0] == "sync"
    assert "-L" in args
    assert args[-2:] == [str(LOCAL), "gdrive:Projects"]


def test_pull_goes_from_remote_to_local():
    args = transfer_args(make(direction="pull"))
    assert args[-2:] == ["gdrive:Projects", str(LOCAL)]
    assert "-L" in args


def test_filter_is_passed():
    args = transfer_args(make())
    assert args[args.index("--filter-from") + 1] == str(FILTER)


def test_drive_deletions_go_to_the_trash():
    assert "--drive-use-trash" in transfer_args(make())


def test_google_docs_are_skipped_both_ways():
    assert "--drive-skip-gdocs" in transfer_args(make())
    assert "--drive-skip-gdocs" in transfer_args(make(direction="pull"))


def test_max_delete_is_passed_when_set():
    assert transfer_args(make())[transfer_args(make()).index("--max-delete") + 1] == "50"
    assert "--max-delete" not in transfer_args(make(max_delete=None))


def test_copy_mode():
    assert transfer_args(make(mode="copy"))[0] == "copy"


def test_backup_dir_is_passed_when_set():
    args = transfer_args(make(direction="pull", backup_dir=Path("/b/2026")))
    assert args[args.index("--backup-dir") + 1] == "/b/2026"


def test_extra_flags_go_before_source_and_target():
    args = transfer_args(make(), extra=["--progress"])
    assert args[-3:] == ["--progress", str(LOCAL), "gdrive:Projects"]


def test_report_flags_for_a_dry_run():
    flags = report_flags(Path("/tmp/r.txt"), dry_run=True)
    assert flags[flags.index("--combined") + 1] == "/tmp/r.txt"
    assert "--dry-run" in flags
    assert flags[flags.index("--retries") + 1] == "1"


def test_report_flags_without_dry_run():
    assert "--dry-run" not in report_flags(Path("/tmp/r.txt"), dry_run=False)


def test_check_compares_local_with_remote_through_the_filter():
    args = check_args(LOCAL, "gdrive:Projects", FILTER, Path("/tmp/r.txt"))
    assert args[0] == "check"
    assert {"-L", "--drive-skip-gdocs"} <= set(args)
    assert args[args.index("--filter-from") + 1] == str(FILTER)
    assert args[-2:] == [str(LOCAL), "gdrive:Projects"]


def test_parse_combined_sorts_paths_by_kind():
    text = "= same.txt\n+ new.txt\n* changed.txt\n- gone.txt\n! broken.txt\n+ dir/new2.txt\n"
    assert parse_combined(text) == Changes(
        new=["new.txt", "dir/new2.txt"],
        changed=["changed.txt"],
        only_on_target=["gone.txt"],
        errors=["broken.txt"],
    )


def test_parse_combined_keeps_spaces_in_names():
    assert parse_combined("+ a b  c.txt\n").new == ["a b  c.txt"]


def test_changes_empty():
    assert parse_combined("= a\n").empty
    assert not parse_combined("+ a\n").empty
