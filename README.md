# gdrive-sync

Sync folders below `~/GDrive` with Google Drive, one folder at a time, from the command line.

`gdrive-sync` is a thin wrapper (command `gds`) around [rclone](https://rclone.org). rclone does the transfer.
`gds` adds what rclone lacks for this use:

- Run `gds push` or `gds pull` inside any folder of `~/GDrive`. The folder maps to the same path on Drive.
- See the list of changes first, then confirm with y/n.
- Exclude files with a `.gdsignore` file in any folder (gitignore-like syntax).

It replaces [odeke-em/drive](https://github.com/odeke-em/drive), which is no longer maintained (see below).

> Status: in development. See [STATUS.md](STATUS.md).

## Install

```bash
sudo zypper install rclone
uv tool install --editable .   # in this repository; puts `gds` on PATH
```

## Set up the Drive remote (once)

rclone's shared Google client ID stops working in 2026, so you need your own. The wizard walks you through it,
from the Google Cloud Console to the browser login, and creates the rclone remote `gdrive:` and the gds config file:

```bash
scripts/setup-drive-remote.sh
```

It follows [Making your own client_id](https://rclone.org/drive/#making-your-own-client-id) in the rclone docs:
own project with the Drive API, consent screen "External" with the Drive scopes, an OAuth client of type
"Desktop app", and a published app. Then it asks for the local folder and the folder on Drive, and at the
end it runs `gds doctor`, which also shows the config file in use.

Two points the rclone docs do not make clear (found on 2026-12-06):

- Google refused a private Gmail address as test user, so "Testing" mode was not usable. Publish the app instead.
- Publishing needs a home page and a privacy policy on a domain you own ("Branding"). A GitHub Pages site is
  enough: [danielmader/gdrive-sync-app](https://github.com/danielmader/gdrive-sync-app) has both pages.
  The wizard checks that the pages answer before it sends you to the Branding page.

## Use

```bash
cd ~/GDrive/Projects
gds push            # upload this folder: shows the changes, asks y/n
gds pull            # download this folder
gds push Projects       # a folder relative to the current folder
gds diff            # compare by checksum, change nothing (reads every file)
```

`push` and `pull` make the target equal to the source (`rclone sync`). With `--copy` they only add and update,
and never delete. `-y` skips the question.

Safety:

- A deletion on Drive goes to the Drive trash.
- A local file that `pull` overwrites or deletes is moved to `~/.local/share/gdrive-sync/backup/<time>/`.
- More than 50 deletions stop the transfer (`max_delete`); `--force` lifts the limit.
- A sync of the whole `~/GDrive` needs `--copy` or `--force`.
- Hidden files and folders (name starts with `.`) are never synced; a `!` line cannot change that.
- Google Docs, Sheets and Slides are skipped in both directions. They stay on Drive; edit them in the browser.

## Two-way sync of chosen folders: `gds bisync`

For a folder that you change in more than one place (this computer, the phone, the browser), use
[`rclone bisync`](https://rclone.org/bisync/) through `gds`:

```bash
gds bisync Notes    # first run: copies both ways, deletes nothing; the folder now uses bisync
gds bisync Notes    # later runs: new, changed and deleted files go both ways
cd ~/GDrive && gds bisync  # all folders that use bisync, one after the other
gds bisync --list          # which folders use bisync
gds bisync Notes --forget   # stop using bisync for the folder; the files stay
```

Each run shows what it would do, per direction, and asks before it starts. Rules:

- Only the folders you started with `gds bisync <folder>` take part; the whole `~/GDrive` never does.
- A file changed on both sides is kept twice, as `name.conflict1` (local) and `name.conflict2` (Drive).
- The first run is a "resync": it copies both ways and deletes nothing; where a file differs on the two sides, the
  newer one wins. The same happens after a failed run, after a change of `local_root` or `remote`, and with
  `--resync`. Files deleted on one side since the last run come back then.
- A new `.gdsignore` rule deletes nothing: the preview lists the files as "excluded now (or deleted on both sides), nothing changes".
- Deletions on Drive go to the Drive trash; local files that bisync overwrites or deletes go to the backup folder.
- `max_delete` applies to the sum of both directions. rclone also stops when every file changed or more than half
  of the files would be deleted; files excluded by a new rule count for rclone here. `--force` lifts these limits.
  `gds bisync` without a folder in `~/GDrive` refuses `--force` and `--resync`; give the folder instead.
- Nested bisync folders (`Notes` and `Notes/sub`) are refused.
- The state per folder (rclone's listings, the two folder paths) is in `~/.local/state/gdrive-sync/bisync/`.

The [rclone bisync docs](https://rclone.org/bisync/) call bisync "an advanced command" and say that files which
change during a run may be lost. Do not edit files of the folder while `gds bisync` runs.

## Exclude files: `.gdsignore`

Put a `.gdsignore` into any folder below `~/GDrive`, also into a folder that a symlink points to. Its rules apply
to that folder and everything below it. The syntax is that of `.gitignore`:

| Line | Excludes |
|---|---|
| `*.tmp` | every file or folder named `*.tmp`, at any depth |
| `build/` | folders named `build` only |
| `/notes.txt` | only `notes.txt` in this folder |
| `docs/draft.md` | a slash in the middle also anchors to this folder |
| `!keep.tmp` | nothing: includes `keep.tmp` again |
| `{{signal-[0-9-]+\.backup}}` | file names that match the regular expression (rclone syntax) |

Lines that start with `#` are comments. The last matching line wins, and a `.gdsignore` in a subfolder wins over
the one of its parent folder.
Different from git: `!` can include a file again even inside an excluded folder.

```bash
gds ignore secret.pdf old-photos/    # adds "/secret.pdf" and "/old-photos/" to the right .gdsignore
gds ignore '*.log'                   # a pattern goes into the .gdsignore of the current folder
gds unignore secret.pdf
gds ignored                          # the active rules, where each comes from, and the excluded files
```

## Configuration

Optional, in `~/.config/gdrive-sync/config.toml`. The defaults:

```toml
local_root = "~/GDrive"
remote = "gdrive:"          # or "gdrive:some/folder"
max_delete = 50             # -1: no limit
backup_root = "~/.local/share/gdrive-sync/backup"
state_root = "~/.local/state/gdrive-sync"
rclone = "rclone"
```

## Move over from odeke-em/drive

Nothing has to be moved. `gds` uses the same local folder and the same Drive.

1. Copy the rules of `~/GDrive/.driveignore` into `~/GDrive/.gdsignore`, each regular expression in `{{...}}`.
   drive accepted a match anywhere in the name; in `{{...}}` the expression must match the whole file name.
2. Run `gds diff` in a few folders. Files that drive uploaded should show no difference.
3. Add `*.desktop` to `~/GDrive/.gdsignore`: drive skipped desktop link files on Linux.
4. Use `gds push` and `gds pull` from now on. The folder `~/GDrive/.gd` of drive can stay; it is hidden and
   never synced.

## Development

```bash
uv run pytest        # tests in tests/test_with_rclone.py need rclone on PATH, else they are skipped
uvx ruff check && uvx ruff format --check && uvx ty check src
```

## Why rclone: analysis of the available tools

Checked on 2026-12-06. Sources: GitHub repository data (`gh api repos/<owner>/<repo>`), the rclone documentation
on rclone.org, the openSUSE package repositories (`zypper search`), and the Insync user forum.

### Requirements

The current setup with odeke-em/drive sets these requirements:

- `~/GDrive` holds about 16 GB in about 13 450 files.
- Many top-level folders in `~/GDrive` are symlinks to folders in other places (for example `~/Documents/...`).
  The sync must follow symlinks.
- Sync is manual, one folder at a time: mostly `push`, sometimes `pull`.
- Some files must never be uploaded (for example messenger backups). Today a single `.driveignore` with regular
  expressions does this. Exclusions per folder are wanted.

### Overview

| Tool | Last commit | Last release | Kind | Verdict |
|---|---|---|---|---|
| [odeke-em/drive](https://github.com/odeke-em/drive) | 2021-02 | v0.4.0, 2020-12 | CLI push/pull | Unmaintained, login broken for new setups |
| [vitalif/grive2](https://github.com/vitalif/grive2) | 2024-07 | none | CLI two-way sync | Barely maintained, login problems |
| [Grive/grive](https://github.com/Grive/grive) | 2018-09 | none | CLI two-way sync | Dead |
| [iwonbigbro/gsync](https://github.com/iwonbigbro/gsync) | 2015-01 | none | CLI rsync clone | Dead |
| [astrada/google-drive-ocamlfuse](https://github.com/astrada/google-drive-ocamlfuse) | 2026-08 | v0.9.1, 2026-07 | FUSE mount | Maintained, but not a sync |
| kio-gdrive (KDE) | - | 26.08.3 in openSUSE | Dolphin `gdrive:/` view | Maintained, but not a sync |
| [Insync](https://www.insynchq.com/) | - | 3.9.x | GUI background sync, paid | No symlinks |
| [rclone](https://github.com/rclone/rclone) | 2026-12 | v1.76.0, 2026-11-06 | CLI copy/sync/bisync/mount | **Chosen** |

No official Google Drive desktop client for Linux was found.

### Details

**odeke-em/drive.** The last commit is from February 2021. Google deprecated the OAuth "out-of-band" (OOB) login that
drive uses. Issue [#1140](https://github.com/odeke-em/drive/issues/1140) (migrate to loopback login) is open
since 2022. Issues [#1146](https://github.com/odeke-em/drive/issues/1146) and
[#1150](https://github.com/odeke-em/drive/issues/1150) report that `drive init` fails. An existing setup works only
as long as its stored login token stays valid. There is no fix to expect.

**grive2.** The last commit is from July 2024, with no releases. Open issue
[#404](https://github.com/vitalif/grive2/issues/404) reports "This app is blocked" at login. grive2 syncs a whole
folder tree in both directions. It does not offer push or pull of a single folder.

**Grive and gsync.** Neither has had a commit for years (2018 and 2015).

**google-drive-ocamlfuse.** Maintained (release v0.9.1 in July 2026). It mounts Drive as a file system. The files
are not kept as a local copy, so this does not replace a sync. It can be useful to browse Drive.

**kio-gdrive.** Shows Drive in Dolphin as `gdrive:/`. Same limit as above: a view, not a local copy.

**Insync.** A commercial GUI client with a one-time price per Google account. According to staff answers in the
Insync forum ([example](https://forums.insynchq.com/t/warnings-about-not-syncing-symlinks/16773)), Insync 3 does
not sync symlinks. Staff suggest adding each symlink target as a separate sync folder instead. With many
symlinked folders this is not practical.

**rclone.** Very active (release v1.76.0 on 2026-11-06, about 61 000 GitHub stars) and packaged in openSUSE.
Functions that matter here:

- `rclone copy` and `rclone sync` transfer in one direction. `sync` also deletes on the target. On Google Drive,
  deleted files go to the trash.
- `rclone bisync` syncs in both directions. Its documentation calls it "an advanced command" and warns that
  "data loss can result" if it is used without care.
- `-L` / `--copy-links` follows symlinks on the local side.
- Filters with glob patterns and regular expressions (`{{regex}}`) through `--filter-from`.
- Google Docs, Sheets and Slides are exported on download (default: docx, xlsx, pptx).
- `--dry-run` shows what would happen.

What rclone does **not** have:

- An ignore file per folder. It has global filter files and `--exclude-if-present` (skips a whole folder that
  contains a marker file).
- The "run it in the folder you are in" workflow of drive.

### Decision

Do not write a new sync engine. Use rclone for the transfer and add a small wrapper for the missing comfort.

Two points shape the setup:

- The rclone documentation says that rclone's shared Google client ID "is being retired and will stop working
  during 2026". Each user needs an own OAuth client ID from the Google Cloud Console.
- Because of the warning above, `gds` uses one-way `push` and `pull`. Two-way `bisync` may come later as an option.
