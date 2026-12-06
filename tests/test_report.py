from gdrive_sync.rclone import Changes
from gdrive_sync.report import describe, labels_for


def test_push_sync_labels():
    labels = labels_for("push", "sync")
    assert labels.only_on_target == "delete on Drive (goes to the Drive trash)"


def test_pull_copy_keeps_local_only_files():
    assert labels_for("pull", "copy").only_on_target == "only local, kept"


def test_describe_groups_and_counts():
    changes = Changes(new=["a", "b"], only_on_target=["c"])
    assert describe(changes, labels_for("push", "sync"), limit=10) == [
        "upload, new (2):",
        "  a",
        "  b",
        "delete on Drive (goes to the Drive trash) (1):",
        "  c",
    ]


def test_describe_cuts_long_lists():
    lines = describe(Changes(new=["a", "b", "c"]), labels_for("push", "sync"), limit=2)
    assert lines == ["upload, new (3):", "  a", "  b", "  ... and 1 more"]


def test_describe_nothing():
    assert describe(Changes(), labels_for("push", "sync"), limit=2) == []
