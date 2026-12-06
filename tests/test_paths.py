from pathlib import Path, PurePosixPath

import pytest

from gdrive_sync.paths import GdsPathError, remote_path, resolve_target


@pytest.fixture
def tree(tmp_path: Path) -> tuple[Path, Path]:
    """A ~/GDrive-like root with a plain folder and a symlinked folder."""
    root = tmp_path / "GDrive"
    (root / "Projects").mkdir(parents=True)
    (root / "Public").mkdir()
    docs = tmp_path / "Documents" / "Club"
    (docs / "sub").mkdir(parents=True)
    (root / "Club").symlink_to(docs)
    return root, docs


def test_root_without_argument_is_dot(tree):
    root, _ = tree
    target = resolve_target(root, cwd=root, arg=None)
    assert target.rel == PurePosixPath(".")
    assert target.local == root


def test_relative_argument(tree):
    root, _ = tree
    assert resolve_target(root, cwd=root, arg="Projects/").rel == PurePosixPath("Projects")


def test_dotdot_is_normalised(tree):
    root, _ = tree
    target = resolve_target(root, cwd=root / "Projects", arg="../Public")
    assert target.rel == PurePosixPath("Public")
    assert target.local == root / "Public"


def test_logical_cwd_through_symlink(tree):
    root, _ = tree
    target = resolve_target(root, cwd=root / "Club", arg="sub")
    assert target.rel == PurePosixPath("Club/sub")
    assert target.local == root / "Club" / "sub"


def test_physical_cwd_inside_symlink_target_maps_back(tree):
    root, docs = tree
    target = resolve_target(root, cwd=docs / "sub", arg=None)
    assert target.rel == PurePosixPath("Club/sub")
    assert target.local == root / "Club" / "sub"


def test_absolute_argument_inside_root(tree):
    root, _ = tree
    assert resolve_target(root, cwd=Path("/"), arg=str(root / "Projects")).rel == PurePosixPath("Projects")


def test_path_outside_root_is_refused(tree, tmp_path):
    root, _ = tree
    with pytest.raises(GdsPathError):
        resolve_target(root, cwd=tmp_path, arg=None)


def test_hidden_metadata_folder_is_refused(tree):
    root, _ = tree
    with pytest.raises(GdsPathError):
        resolve_target(root, cwd=root, arg=".gd")


@pytest.mark.parametrize(
    ("remote", "rel", "expected"),
    [
        ("gdrive:", ".", "gdrive:"),
        ("gdrive:", "a/b", "gdrive:a/b"),
        ("gdrive:base", "a", "gdrive:base/a"),
        ("gdrive:base/", ".", "gdrive:base"),
    ],
)
def test_remote_path(remote, rel, expected):
    assert remote_path(remote, PurePosixPath(rel)) == expected


def test_dotdot_behind_a_symlink_is_refused(tree):
    root, docs = tree
    (docs.parent / "x").mkdir()
    (root / "x").mkdir()
    with pytest.raises(GdsPathError, match="symlink"):
        resolve_target(root, cwd=root / "Club", arg="../x")


def test_dotdot_without_symlink_is_fine(tree):
    root, _ = tree
    assert resolve_target(root, cwd=root / "Projects", arg="../Public").rel == PurePosixPath("Public")
