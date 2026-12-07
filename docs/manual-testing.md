# Manual tests against the real Drive

The automated tests run rclone against a local folder. These steps check `gds` against the real Google Drive.
Use a scratch folder first, then real folders. Tick a box when the result matches.

## 1. Setup

- [ ] `gds doctor` shows the config file, the local root, the remote, and no error.

## 2. Compare, change nothing

- [ ] `gds diff` in a plain folder: no differences, or only differences you expect.
- [ ] `gds diff` in a symlinked folder: the same.
- [ ] `gds diff` in a folder with excluded files (for example the backups from `.driveignore`): the excluded files
  are not listed.

## 3. Push and pull in a scratch folder

Create the folder `~/GDrive/TEMP/gds-test/` yourself, with two small text files `a.txt` and `b.txt`.

- [ ] `gds push` in the folder: the preview lists both files as new; answer `n`, nothing changes on Drive.
- [ ] `gds push` again, answer `y`: both files are on Drive.
- [ ] Change `a.txt` in the browser (or upload a new version), then `gds pull`: the preview lists `a.txt` as
  changed; after `y` the local file has the new content, and the old one is in
  `~/.local/share/gdrive-sync/backup/<time>/`.
- [ ] Delete `b.txt` locally, then `gds push --copy`: nothing is deleted on Drive.
- [ ] `gds push`: the preview lists `b.txt` as deleted; after `y` it is in the Drive trash.

## 4. `.gdsignore`

- [ ] `gds ignore '*.tmp'` in the scratch folder, create `x.tmp`, then `gds ignored`: it shows the rule and lists `x.tmp`.
- [ ] `gds push`: the preview does not list `x.tmp`.
- [ ] `gds unignore '*.tmp'`, then `gds push`: the preview lists `x.tmp` as new.

## 5. Real pushes

- [ ] A folder with names that contain `/` on Drive (rclone shows them as `／` locally): `gds push`, check the
  preview, run it, then check on Drive that these files are not there twice.
- [ ] `gds diff` in that folder afterwards: no differences.
- [ ] A symlinked folder with subfolder excludes in its `.gdsignore`: `gds push`; the excluded subfolders stay local
  only.

## 6. `gds bisync` in a scratch folder

Create the folder `~/GDrive/TEMP/gds-bisync/` yourself, with two small text files.

- [ ] `gds bisync TEMP/gds-bisync`: it says "Resync, first run for this folder"; after `y` both files are on Drive.
- [ ] `gds bisync --list` shows the folder.
- [ ] Change a file locally and another one in the browser, then `gds bisync TEMP/gds-bisync`: the preview lists one
  change per direction; after `y` both sides are equal.
- [ ] Delete a file in the browser, run again: the preview says "deleted on Drive -> delete locally"; the local file
  goes to the backup folder.
- [ ] Change the same file on both sides, run again: both versions are kept as `.conflict1` (local) and
  `.conflict2` (Drive).
- [ ] Add a `.gdsignore` rule for one file, run again: the preview lists it as "excluded now (or deleted on both
  sides), nothing changes"; the file stays on both sides.
- [ ] `gds bisync TEMP/gds-bisync/sub` (create `sub` first): refused, "already uses bisync".
- [ ] `cd ~/GDrive && gds bisync`: runs all bisync folders one after the other.
- [ ] `gds bisync TEMP/gds-bisync --forget`: the folder no longer shows in `--list`; the files stay.

## 7. Clean up and switch

- [ ] Delete `~/GDrive/TEMP/gds-test/` and `~/GDrive/TEMP/gds-bisync/` locally and on Drive.
- [ ] Choose the real folders for `gds bisync` and run the first resync on each.
- [ ] Stop using drive. Keep `~/GDrive/.gd` until `gds` has worked for some weeks.
