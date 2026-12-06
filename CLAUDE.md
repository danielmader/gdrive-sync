# gdrive-sync

Wrapper `gds` around rclone; see README.md for use and STATUS.md for the state of the work.

- Commands: `uv run pytest`, `uvx ruff check`, `uvx ruff format --check`, `uvx ty check`.
- `tests/test_with_rclone.py` runs the real rclone against a local folder as the "remote"; it is skipped when
  rclone is not on PATH. Never run tests or experiments against the real Drive remote without the owner's OK.
- `.gdsignore` semantics live in the docstring of `src/gdrive_sync/ignorefiles.py`; keep README's table in step.
