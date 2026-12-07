# Status

As of 2026-12-06.

## Done

- Tool analysis (README, "Why rclone"). Decision: rclone plus the wrapper `gds`, one-way push/pull.
- `gds push|pull|diff|ignore|unignore|ignored|doctor` with tests; the tests in `tests/test_with_rclone.py` run
  the real rclone 1.76.0 against a local folder.
- Setup wizard `scripts/setup-drive-remote.sh`, used successfully once: own client ID, published app, remote
  `gdrive:`, `gds doctor` passes.
- First runs against the real Drive, previews only:
  - A folder that drive had pushed: new local files, one changed file, and 10 files whose names differ between
    the tools (local `%2F`, on Drive `/`, shown by rclone as `／`). A push uploads the local names and moves
    the old ones to the Drive trash.
  - A new symlinked folder with two subfolder excludes: the preview lists the same files as `find` with the same
    exclusions.

- The first real pushes of both test folders worked, and the owner went through
  [docs/manual-testing.md](docs/manual-testing.md) with no problems found (owner, 2026-12-07).
- Published at https://github.com/danielmader/gdrive-sync (2026-12-06).
- No `--add-only` (drive's `-no-clobber`): `--copy` is enough, updating changed files is wanted (owner,
  2026-12-06).

- `gds bisync` for chosen folders (owner's wish, 2026-12-06): preview per direction and a question before each
  run; tested with the real rclone against a local folder and by hand against the real Drive.

## Open

- Stop using drive; keep `~/GDrive/.gd` for some weeks before removing it.

## Later, optional

- A systemd user timer for `gds bisync` (needs a way to run without the question, e.g. only when nothing is
  deleted).
- Dolphin service menu "exclude from GDrive" that calls `gds ignore`.
