from pathlib import Path, PurePosixPath

import pytest

from gdrive_sync.ignorefiles import (
    IgnoreFile,
    IgnoreFileError,
    Rule,
    add_line,
    entry_for,
    filter_text,
    find_ignore_files,
    remove_line,
    rules_for_target,
)


def rules(files: dict[str, str], target: str = "T") -> list[tuple[str, str]]:
    """Translate {folder relative to ~/GDrive: file text} for `target`."""
    ignore_files = [IgnoreFile(PurePosixPath(d), text) for d, text in files.items()]
    return [(r.action, r.pattern) for r in rules_for_target(ignore_files, PurePosixPath(target))]


# --- a .gdsignore in the folder being synced -------------------------------


def test_unanchored_name_matches_file_or_folder_anywhere():
    assert rules({"T": "*.tmp"}) == [("-", "*.tmp"), ("-", "*.tmp/**")]


def test_trailing_slash_matches_folders_only():
    assert rules({"T": "build/"}) == [("-", "build/**")]


def test_leading_slash_anchors_to_the_folder_of_the_file():
    assert rules({"T": "/notes.txt"}) == [("-", "/notes.txt"), ("-", "/notes.txt/**")]


def test_slash_in_the_middle_anchors_too():
    assert rules({"T": "a/b"}) == [("-", "/a/b"), ("-", "/a/b/**")]


def test_leading_double_star_means_any_depth():
    assert rules({"T": "**/cache"}) == [("-", "cache"), ("-", "cache/**")]


def test_double_star_in_the_middle_also_matches_zero_folders():
    assert rules({"T": "a/**/b"}) == [
        ("-", "/a/b"),
        ("-", "/a/b/**"),
        ("-", "/a/**/b"),
        ("-", "/a/**/b/**"),
    ]


def test_exclamation_mark_re_includes():
    assert rules({"T": "!keep.tmp"}) == [("+", "keep.tmp"), ("+", "keep.tmp/**")]


def test_comments_and_blank_lines_are_skipped():
    assert rules({"T": "# comment\n\n   \n*.tmp\n"}) == [("-", "*.tmp"), ("-", "*.tmp/**")]


def test_escaped_hash_and_exclamation_are_literal():
    assert rules({"T": "\\#x\n\\!y"}) == [
        ("-", "!y"),
        ("-", "!y/**"),
        ("-", "#x"),
        ("-", "#x/**"),
    ]


def test_regex_line_passes_through_for_files_only():
    assert rules({"T": r"{{threema-backup_.*\.zip}}"}) == [("-", r"{{threema-backup_.*\.zip}}")]


def test_curly_braces_are_escaped_for_rclone():
    assert rules({"T": "{x}"}) == [("-", r"\{x\}"), ("-", r"\{x\}/**")]


# --- a .gdsignore in a subfolder of the synced folder ----------------------


def test_subfolder_unanchored_applies_at_every_depth_below_it():
    assert rules({"T/sub": "*.tmp"}) == [
        ("-", "/sub/*.tmp"),
        ("-", "/sub/*.tmp/**"),
        ("-", "/sub/**/*.tmp"),
        ("-", "/sub/**/*.tmp/**"),
    ]


def test_subfolder_anchored_is_prefixed():
    assert rules({"T/sub": "/a/b"}) == [("-", "/sub/a/b"), ("-", "/sub/a/b/**")]


def test_subfolder_regex_is_prefixed():
    assert rules({"T/sub": "{{x.*}}"}) == [("-", "/sub/{{x.*}}"), ("-", "/sub/**/{{x.*}}")]


def test_glob_characters_in_folder_names_are_escaped():
    assert rules({"T/a[1]": "/x/"}) == [("-", r"/a\[1]/x/**")]


# --- a .gdsignore in a parent folder of the synced folder ------------------


def test_parent_unanchored_applies_unchanged():
    assert rules({".": "*.backup"}, target="Club") == [("-", "*.backup"), ("-", "*.backup/**")]


def test_parent_anchored_into_target_is_re_rooted():
    assert rules({".": "/Club/x"}, target="Club") == [("-", "/x"), ("-", "/x/**")]


def test_parent_anchored_glob_matches_target_folder_name():
    assert rules({".": "/Cl*/x/"}, target="Club") == [("-", "/x/**")]


def test_parent_anchored_elsewhere_is_dropped():
    assert rules({".": "/Projects/x"}, target="Club") == []


def test_parent_anchored_at_target_itself_covers_everything():
    assert rules({".": "/Club"}, target="Club/sub") == [("-", "/**")]


# --- order: last match wins in gitignore, first match wins in rclone ------


def test_lines_of_one_file_are_reversed():
    assert rules({"T": "*.log\n!keep.log"}) == [
        ("+", "keep.log"),
        ("+", "keep.log/**"),
        ("-", "*.log"),
        ("-", "*.log/**"),
    ]


def test_deeper_files_come_first_parents_last():
    order = rules({".": "a", "T": "b", "T/sub": "/c"}, target="T")
    assert [pattern for _, pattern in order] == ["/sub/c", "/sub/c/**", "b", "b/**", "a", "a/**"]


def test_rule_source_names_file_and_line():
    files = [IgnoreFile(PurePosixPath("T/sub"), "# x\n*.tmp")]
    first = rules_for_target(files, PurePosixPath("T"))[0]
    assert first.source == "T/sub/.gdsignore:2"


def test_files_outside_target_and_its_parents_are_ignored():
    assert rules({"Other": "*.tmp"}, target="T") == []


# --- filter file -----------------------------------------------------------


def test_filter_text_excludes_hidden_paths_first():
    text = filter_text([Rule("-", "*.tmp", "T/.gdsignore:1")])
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]
    assert lines == ["- .*", "- .*/**", "- *.tmp"]
    assert "# T/.gdsignore:1" in text


# --- finding the files on disk ---------------------------------------------


def test_find_ignore_files_in_parents_and_below_through_symlinks(tmp_path: Path):
    root = tmp_path / "GDrive"
    (root / "Projects").mkdir(parents=True)
    (root / ".gdsignore").write_text("*.backup\n")
    (root / "Projects" / ".gdsignore").write_text("not a parent\n")
    docs = tmp_path / "Documents" / "Club"
    (docs / "sub").mkdir(parents=True)
    (docs / "sub" / ".gdsignore").write_text("*.tmp\n")
    (docs / "sub" / "loop").symlink_to(docs)
    (root / "Club").symlink_to(docs)

    found = find_ignore_files(root, PurePosixPath("Club"))

    assert {(str(f.directory), f.text) for f in found} == {
        (".", "*.backup\n"),
        ("Club/sub", "*.tmp\n"),
    }


@pytest.mark.parametrize("target", [".", "Club"])
def test_find_ignore_files_without_any(tmp_path: Path, target: str):
    root = tmp_path / "GDrive"
    (root / "Club").mkdir(parents=True)
    assert find_ignore_files(root, PurePosixPath(target)) == []


# --- editing .gdsignore files ----------------------------------------------


def test_entry_for_file_is_anchored():
    assert entry_for("notes.txt", is_dir=False) == "/notes.txt"


def test_entry_for_folder_has_trailing_slash():
    assert entry_for("build", is_dir=True) == "/build/"


def test_entry_for_escapes_glob_characters():
    assert entry_for("a*b?[c]\\d", is_dir=False) == "/a\\*b\\?\\[c]\\\\d"


def test_entry_for_round_trips_through_translation():
    files = [IgnoreFile(PurePosixPath("T"), entry_for("{x}[1]", is_dir=False))]
    assert [r.pattern for r in rules_for_target(files, PurePosixPath("T"))] == [
        "/\\{x\\}\\[1]",
        "/\\{x\\}\\[1]/**",
    ]


def test_add_line_appends_with_newline():
    assert add_line("", "/a") == "/a\n"
    assert add_line("x", "/a") == "x\n/a\n"


def test_add_line_does_not_duplicate():
    assert add_line("/a\n", "/a") == "/a\n"


def test_remove_line():
    assert remove_line("x\n/a\ny\n", "/a") == ("x\ny\n", True)
    assert remove_line("x\n", "/a") == ("x\n", False)


# --- review round 1 --------------------------------------------------------


def test_parent_double_star_matches_into_target():
    assert rules({".": "docs/**/x.txt"}, target="docs/sub") == [("-", "x.txt"), ("-", "x.txt/**")]


def test_parent_leading_double_star_is_unanchored():
    assert rules({".": "/**/secret.txt"}, target="Docs") == [("-", "secret.txt"), ("-", "secret.txt/**")]


def test_parent_double_star_then_fixed_part():
    assert rules({".": "/a/**/b/c"}, target="a/b") == [("-", "/c"), ("-", "/c/**"), ("-", "b/c"), ("-", "b/c/**")]


def test_parent_negation_of_the_target_itself_emits_nothing():
    assert rules({".": "*.tmp\n!a/b"}, target="a/b") == [("-", "*.tmp"), ("-", "*.tmp/**")]


def test_leading_slash_double_star_is_unanchored():
    assert rules({"T": "/**/foo"}) == [("-", "foo"), ("-", "foo/**")]


def test_every_combination_of_double_star_folders():
    patterns = [p for _, p in rules({"T": "a/**/b/**/c/"})]
    assert sorted(patterns) == sorted(["/a/b/c/**", "/a/**/b/c/**", "/a/b/**/c/**", "/a/**/b/**/c/**"])


def test_escaped_brace_written_by_the_user_is_kept():
    assert rules({"T": "\\{x"}) == [("-", "\\{x"), ("-", "\\{x/**")]


def test_same_real_folder_linked_twice_is_read_for_both(tmp_path: Path):
    root = tmp_path / "GDrive"
    root.mkdir()
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / ".gdsignore").write_text("*.tmp\n")
    (root / "A").symlink_to(shared)
    (root / "B").symlink_to(shared)

    found = find_ignore_files(root, PurePosixPath("."))

    assert sorted(str(f.directory) for f in found) == ["A", "B"]


def test_unreadable_ignore_file_names_the_file(tmp_path: Path):
    root = tmp_path / "GDrive"
    root.mkdir()
    (root / ".gdsignore").write_bytes(b"\xff\xfe*.tmp")
    with pytest.raises(IgnoreFileError, match=r"\.gdsignore"):
        find_ignore_files(root, PurePosixPath("."))
