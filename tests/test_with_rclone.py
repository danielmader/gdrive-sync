"""End-to-end tests with the real rclone binary and a local folder as the "remote"."""

import shutil
from pathlib import Path

import pytest

from gdrive_sync.cli import main

pytestmark = pytest.mark.skipif(shutil.which("rclone") is None, reason="rclone is not installed")


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    root = tmp_path / "GDrive"
    remote = tmp_path / "remote"
    remote.mkdir()
    docs = tmp_path / "Documents" / "Club"
    docs.mkdir(parents=True)
    root.mkdir()
    (root / "Club").symlink_to(docs)
    config = tmp_path / "config.toml"
    config.write_text(
        f'local_root = "{root}"\nremote = "{remote}"\nbackup_root = "{tmp_path / "backup"}"\nmax_delete = 5\n'
        f'state_root = "{tmp_path / "state"}"\n'
    )
    monkeypatch.chdir(root)
    monkeypatch.setenv("PWD", str(root))
    return root, remote, config


def gds(config: Path, *args: str) -> int:
    return main(["--config", str(config), *args])


def files(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def write(path: Path, text: str = "x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_push_follows_symlink_and_applies_ignore_files(setup):
    root, remote, config = setup
    docs = (root / "Club").resolve()
    write(docs / "a.txt")
    write(docs / "b.tmp")
    write(docs / "sub" / "keep.tmp")
    write(docs / "sub" / "c.tmp")
    write(docs / ".hidden")
    write(docs / "build" / "out.bin")
    write(docs / ".gdsignore", "*.tmp\nbuild/\n")
    write(docs / "sub" / ".gdsignore", "!keep.tmp\n")
    write(root / ".gdsignore", "{{signal-[0-9]+\\.backup}}\n")
    write(docs / "signal-2026.backup")

    assert gds(config, "push", "Club", "--yes") == 0

    assert files(remote / "Club") == {"a.txt", "sub/keep.tmp"}


def test_push_sync_deletes_on_remote_but_respects_max_delete(setup):
    root, remote, config = setup
    for i in range(7):
        write(remote / "Club" / f"old{i}.txt")
    write(root / "Club" / "new.txt")

    assert gds(config, "push", "Club", "--yes") == 2
    assert len(files(remote / "Club")) == 7

    assert gds(config, "push", "Club", "--yes", "--force") == 0
    assert files(remote / "Club") == {"new.txt"}


def test_push_copy_never_deletes(setup):
    root, remote, config = setup
    write(remote / "Club" / "only-remote.txt")
    write(root / "Club" / "new.txt")

    assert gds(config, "push", "Club", "--copy", "--yes") == 0

    assert files(remote / "Club") == {"only-remote.txt", "new.txt"}


def test_pull_moves_deleted_local_files_to_backup(setup, tmp_path):
    root, remote, config = setup
    write(remote / "Club" / "from-drive.txt")
    write(root / "Club" / "local-only.txt")
    write(root / "Club" / ".gdsignore", "")

    assert gds(config, "pull", "Club", "--yes") == 0

    assert files((root / "Club").resolve()) == {"from-drive.txt", ".gdsignore"}
    assert [p.name for p in (tmp_path / "backup").rglob("*.txt")] == ["local-only.txt"]


def test_sync_of_root_needs_force_or_copy(setup):
    _, _, config = setup
    assert gds(config, "push", "--yes") == 2


def test_nothing_to_do(setup, capsys):
    root, _remote, config = setup
    write(root / "Club" / "a.txt", "same")
    assert gds(config, "push", "Club", "--yes") == 0
    capsys.readouterr()
    assert gds(config, "push", "Club", "--yes") == 0
    assert "Nothing to do." in capsys.readouterr().out


def test_diff_reports_differences(setup, capfd):
    root, remote, config = setup
    write(root / "Club" / "local.txt")
    write(remote / "Club" / "remote.txt")
    assert gds(config, "diff", "Club") == 1
    out, err = capfd.readouterr()
    assert "ERROR" not in err  # rclone logs each difference as an error; the list says it already
    assert "only local (1):\n  local.txt" in out
    assert "only on Drive (1):\n  remote.txt" in out


def test_ignore_then_ignored_lists_the_file(setup, capsys):
    root, _, config = setup
    write(root / "Club" / "secret.txt")
    write(root / "Club" / "public.txt")

    assert gds(config, "ignore", "Club/secret.txt") == 0
    assert (root / "Club" / ".gdsignore").read_text() == "/secret.txt\n"
    capsys.readouterr()

    assert gds(config, "ignored", "Club") == 0
    out = capsys.readouterr().out
    assert "Excluded local files (1):\n  secret.txt\n" in out
    assert "Hidden files, always excluded: 1" in out

    assert gds(config, "unignore", "Club/secret.txt") == 0
    assert not (root / "Club" / ".gdsignore").exists()


def test_re_include_inside_an_excluded_folder(setup):
    """Records rclone's behaviour; gitignore itself cannot re-include below an excluded folder."""
    root, remote, config = setup
    write(root / "Club" / "build" / "keep.txt")
    write(root / "Club" / "build" / "drop.txt")
    write(root / "Club" / ".gdsignore", "build/\n!build/keep.txt\n")

    assert gds(config, "push", "Club", "--yes") == 0

    assert files(remote / "Club") == {"build/keep.txt"}


# --- bisync ------------------------------------------------------------------


def test_bisync_first_run_copies_both_ways_and_enables_the_folder(setup, capsys):
    root, remote, config = setup
    write(root / "Club" / "local.txt")
    write(remote / "Club" / "drive.txt")

    assert gds(config, "bisync", "Club", "--yes") == 0

    assert files((root / "Club").resolve()) == {"local.txt", "drive.txt"}
    assert files(remote / "Club") == {"local.txt", "drive.txt"}
    assert "Done." in capsys.readouterr().out
    assert gds(config, "bisync", "--list") == 0
    assert capsys.readouterr().out.strip().endswith("Club")


def test_bisync_carries_deletions_and_new_files_both_ways(setup, tmp_path):
    root, remote, config = setup
    write(root / "Club" / "a.txt")
    write(root / "Club" / "b.txt")
    assert gds(config, "bisync", "Club", "--yes") == 0
    (root / "Club" / "a.txt").unlink()
    (remote / "Club" / "b.txt").unlink()
    write(remote / "Club" / "c.txt")

    assert gds(config, "bisync", "Club", "--yes") == 0

    assert files((root / "Club").resolve()) == {"c.txt"}
    assert files(remote / "Club") == {"c.txt"}
    assert [p.name for p in (tmp_path / "backup").rglob("*.txt")] == ["b.txt"]


def test_bisync_keeps_both_versions_of_a_conflict(setup):
    root, remote, config = setup
    write(root / "Club" / "f.txt", "same")
    write(root / "Club" / "other.txt", "unchanged")
    assert gds(config, "bisync", "Club", "--yes") == 0
    write(root / "Club" / "f.txt", "local edit")
    write(remote / "Club" / "f.txt", "drive edit, longer")

    assert gds(config, "bisync", "Club", "--yes") == 0

    both = {"f.txt.conflict1", "f.txt.conflict2", "other.txt"}
    assert files(remote / "Club") == both
    assert files((root / "Club").resolve()) == both


def test_bisync_stops_when_all_files_changed_unless_forced(setup, capsys):
    root, remote, config = setup
    write(root / "Club" / "f.txt", "same")
    assert gds(config, "bisync", "Club", "--yes") == 0
    write(root / "Club" / "f.txt", "local edit")
    write(remote / "Club" / "f.txt", "drive edit, longer")
    capsys.readouterr()

    assert gds(config, "bisync", "Club", "--yes") == 2
    err = capsys.readouterr().err
    assert "all files were changed" in err
    assert "--force" in err
    assert '{"time"' not in err

    assert gds(config, "bisync", "Club", "--yes", "--force") == 0


def test_bisync_new_ignore_rule_keeps_files_on_both_sides_without_resync(setup, capsys):
    root, remote, config = setup
    for name in ("x.tmp", "a.txt", "b.txt", "c.txt", "d.txt"):
        write(root / "Club" / name)
    assert gds(config, "bisync", "Club", "--yes") == 0
    (root / "Club" / "b.txt").unlink()
    write(root / "Club" / ".gdsignore", "*.tmp\n")
    capsys.readouterr()

    assert gds(config, "bisync", "Club", "--yes") == 0

    out = capsys.readouterr().out
    assert "copies only" not in out
    assert "excluded now (or deleted on both sides), nothing changes (1):\n  x.tmp" in out
    kept = {"x.tmp", "a.txt", "c.txt", "d.txt"}  # b.txt deleted, not brought back by a resync
    assert files(remote / "Club") == kept
    assert files((root / "Club").resolve()) == kept | {".gdsignore"}


def test_bisync_backups_of_two_folders_in_one_run_stay_apart(setup, tmp_path):
    root, remote, config = setup
    write(root / "Club" / "todo.txt", "club")
    write(root / "Other" / "todo.txt", "other")
    write(root / "Club" / "keep.txt")
    write(root / "Other" / "keep.txt")
    assert gds(config, "bisync", "Club", "--yes") == 0
    assert gds(config, "bisync", "Other", "--yes") == 0
    (remote / "Club" / "todo.txt").unlink()
    (remote / "Other" / "todo.txt").unlink()

    assert gds(config, "bisync", "--yes") == 0

    backups = {p.read_text() for p in (tmp_path / "backup").rglob("todo.txt")}
    assert backups == {"club", "other"}


def test_bisync_all_folders_go_on_after_an_error(setup, capsys):
    root, remote, config = setup
    write(root / "Club" / "a.txt")
    write(root / "Other" / "o.txt")
    assert gds(config, "bisync", "Club", "--yes") == 0
    assert gds(config, "bisync", "Other", "--yes") == 0
    import shutil

    shutil.rmtree((root / "Club").resolve())
    (root / "Club").unlink()
    write(root / "Other" / "later.txt")

    assert gds(config, "bisync", "--yes") == 2
    assert "later.txt" in files(remote / "Other")


def test_bisync_all_folders_refuse_force_and_resync(setup):
    _, _, config = setup
    assert gds(config, "bisync", "--yes", "--force") == 2
    assert gds(config, "bisync", "--yes", "--resync") == 2


def test_bisync_in_the_root_runs_only_enabled_folders(setup):
    root, remote, config = setup
    write(root / "Club" / "a.txt")
    write(root / "Other" / "o.txt")
    assert gds(config, "bisync", "Club", "--yes") == 0
    write(root / "Club" / "later.txt")

    assert gds(config, "bisync", "--yes") == 0

    assert "later.txt" in files(remote / "Club")
    assert not (remote / "Other").exists()


def test_bisync_of_the_root_itself_is_refused(setup):
    _, _, config = setup
    assert gds(config, "bisync", ".", "--yes") == 2


def test_bisync_respects_max_delete(setup):
    root, remote, config = setup
    for i in range(7):
        write(root / "Club" / f"f{i}.txt")
    assert gds(config, "bisync", "Club", "--yes") == 0
    for i in range(7):
        (root / "Club" / f"f{i}.txt").unlink()

    assert gds(config, "bisync", "Club", "--yes") == 2
    assert len(files(remote / "Club")) == 7


def test_bisync_forget(setup, capsys):
    root, _, config = setup
    write(root / "Club" / "a.txt")
    assert gds(config, "bisync", "Club", "--yes") == 0
    assert gds(config, "bisync", "Club", "--forget") == 0
    assert gds(config, "bisync", "Club", "--forget") == 1
    capsys.readouterr()
    assert gds(config, "bisync", "--list") == 0
    assert "Club" not in capsys.readouterr().out


def test_bisync_resync_keeps_the_newer_version(setup):
    root, remote, config = setup
    import os

    write(root / "Club" / "f.txt", "old local")
    write(remote / "Club" / "f.txt", "new on drive")
    os.utime(root / "Club" / "f.txt", (1_000_000_000, 1_000_000_000))

    assert gds(config, "bisync", "Club", "--yes") == 0

    assert (root / "Club" / "f.txt").read_text() == "new on drive"


def test_bisync_refuses_nested_folders(setup, capsys):
    root, _, config = setup
    write(root / "Club" / "sub" / "a.txt")
    write(root / "Club" / "b.txt")
    assert gds(config, "bisync", "Club", "--yes") == 0
    capsys.readouterr()

    assert gds(config, "bisync", "Club/sub", "--yes") == 2
    assert "already uses bisync" in capsys.readouterr().err
