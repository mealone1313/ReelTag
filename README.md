# ReelTag

<p align="center">
  <img src="assets/ReelTag.png" alt="ReelTag" width="160">
</p>

ReelTag is a lightweight desktop video library for organizing local media with
searchable tags. It keeps only video paths, content hashes, and tags in a local
SQLite database; video files and thumbnail images are never copied into the
library.

## Download and first run

The easiest way to use ReelTag is the tested portable package from
[GitHub Releases](https://github.com/mealone1313/ReelTag/releases/latest).
Python, PySide6, and FFmpeg are already included.

### Linux x64

1. Download the Linux x64 archive from
   [GitHub Releases](https://github.com/mealone1313/ReelTag/releases/latest).
2. Extract the archive:

   ```bash
   tar -xzf /path/to/downloaded-linux-archive
   cd /path/to/extracted-portable-folder
   ```

3. Run `./ReelTag`.

The Linux package is built on Fedora 45 and is intended for Fedora 45 or newer.
Keep the complete extracted folder together; moving only the `ReelTag`
executable is not supported.

### Windows x64

1. Download the Windows x64 archive from
   [GitHub Releases](https://github.com/mealone1313/ReelTag/releases/latest).
2. Right-click the ZIP file, choose **Extract All**, and select a normal
   writable folder. Do not run the app from inside the ZIP preview.
3. Open the extracted portable folder and run `ReelTag.exe`. Keep
   `_internal/`, `tools/`, `ReelTagData/`, and `VLC-extension/` beside the
   executable.

The Windows download is a portable ZIP, not a Windows installer. It does not
register an uninstaller, add a Start-menu entry, or modify the registry.
Windows may show an unknown-publisher or Microsoft Defender SmartScreen screen
for an unsigned package, or for a newly trusted publisher. Leave SmartScreen
and Defender enabled. Verify the download against the published SHA-256
manifest and review the linked tagged source before deciding whether to use it.
If the executable has a digital signature, open its Properties dialog and
inspect **Digital Signatures** to verify the publisher and timestamp. A correct
signature does not guarantee that SmartScreen reputation has already
accumulated.

Keep the complete extracted folder together. A tagged Windows release is
signed and timestamped only when both signing secrets are configured. Otherwise
it is explicitly labeled an **unsigned portable/source-available** build. A
`WINDOWS-SIGNING-STATUS.txt` file inside the package records which case
applies.

Both packages store their local library and settings in `ReelTagData/`. Existing
portable libraries in `ReeltagData/` remain supported. You do
not need to install VLC unless you want playback, playlist, or live-tagging
integration with VLC.

The published v0.1.3 artifacts retain their original legacy `Reeltag-*`
filenames. New packages use the canonical `ReelTag-*` names.

## Highlights

- Search tags with OR, comma-separated terms, or `AND` matching.
- Add individual videos or recursively scan a folder, with cancellable
  validation and atomic batch imports.
- Filter a library by the parent-folder category of each video.
- Add, remove, edit, and relink tags when media files move.
- Generate thumbnails and combined runtimes with FFmpeg.
- Complete tags from existing suggestions while editing.
- Play the current result set in a supported media player.
- Save search-result playlists into a running VLC instance.
- Tag the currently playing local video through a VLC extension.
- Use cinematic light and electric-dark Qt themes; the selected appearance is saved.
- Open the main window at 1347×748 on displays that have enough room.
- Resize the window with fonts, controls, cards, tables, and spacing scaled
  proportionally from the 1347×748 design layout.
- Scroll the primary interface vertically or horizontally when the window is
  smaller than its content, keeping every control reachable.
- Build portable Linux and Windows packages for use from a USB drive.

## Appearance

The standard theater theme uses backdrop `#2F040E`, mahogany `#4E1B1D`,
champagne text `#FFFFD3`, gold `#FFB800`, theater pink `#FF69B4`, and
deep-shadow panels `#120305`.

Dark mode uses deep navy-black `#000510`, blue-black frames `#1F1F2E`,
light-blue text `#ADD8E6`, electric blue `#00FFFF`, magenta `#FF1493`, and
deep-sky selection `#00BFFF`. Use **Dark mode** at the bottom of the window to
switch themes; the choice is saved for the next launch.

The Qt frontend uses a cinematic palette with near-black `#0B0B0C` backgrounds,
charcoal panels, curtain-red primary actions `#C22E2E`, brass `#E2B44B`, and
projector-blue accents `#4EA8DE`.

### Screenshots

<p align="center">
  <img src="previews/screenshots/alt-2-cut-list.png"
       alt="ReelTag compact Library queue layout" width="900">
</p>

The current compact layout keeps the command rail, result queue, and
video inspector visible together.

<p align="center">
  <img src="assets/screenshots/reeltag-library.png"
       alt="Earlier ReelTag library layout exploration in the light theme" width="900">
</p>

<p align="center">
  <img src="assets/screenshots/reeltag-library-dark.png"
       alt="Earlier ReelTag library layout exploration in dark mode" width="900">
</p>

The screenshots use generated sample filenames and tags; no personal media or
metadata is included.

## Requirements

- Python 3.10 or newer
- PySide6
- FFmpeg and `ffprobe` for thumbnails and duration totals
- VLC for live tagging and running-playlist integration

FFmpeg and VLC are optional for the core library workflow. Features that depend
on unavailable tools are disabled or reported by the app.

## PySide6 frontend

ReelTag runs from a source checkout; installing the application with `pip
install .` is not supported. Install its PySide6 dependency and run it with:

```bash
python3 -m pip install -r requirements-qt.txt
python3 ReelTagQt.py
```

The Qt frontend provides library search, thumbnails, tagging, video
import/removal, playback, running-playlist integration, folder relinking,
themes, and VLC live tagging. Right-clicking one or more result rows and
choosing **Play selected** plays all currently selected videos.

Every file or folder prompt uses the same themed ReelTag chooser, with a
locations sidebar, editable path, folder navigation, search, grid/list views,
sorting, and a large-thumbnail video view. Add videos supports extended
selection: click selects one, Ctrl+click toggles individual files, Shift+click
selects a contiguous range, Ctrl+A selects all, and Enter opens the selection.
Executable, database-backup, and folder actions use the same interface with
single, context-appropriate filtering.

The main window uses the compact **Library queue** layout: a narrow navigation
rail, a searchable results table with bulk actions, and a persistent video
inspector for playback and quick tagging. Search and selection remain in the
center while player, tag, relink, and playlist controls stay visible at the
side. All three original layout explorations remain available as isolated
synthetic-data backups under `previews/`.

## Linux installation

From the project directory, run:

```bash
./install-video-tags.sh
```

The installer requires PySide6 and checks for FFmpeg. It can install missing
FFmpeg packages with `apt`, `dnf`, `zypper`, or `pacman` after confirmation. If
VLC is available, the installer also installs the live-tagging extension.

ReelTag is installed in `~/.local/opt/reeltag` with one desktop entry in the
user applications menu. Restart VLC after installation. Run the installer again
from an updated checkout to update the app and integration. The launcher opens
`ReelTagQt.py` and remembers the exact Python interpreter and import path
that had PySide6 during installation, so the desktop environment cannot select
a different Python or lose custom user-site packages. If the system has a
Desktop folder, the installer also adds a clickable **ReelTag** shortcut
there. The application window and shortcut use the ReelTag icon; rerun the
installer after updating to refresh it. On upgrades it removes obsolete Tkinter
executables and desktop entries.
The launcher replaces
`~/reeltag-launch.log` on each attempt, so the file contains only the latest
startup result, and shows a desktop notification if startup fails.

### Linux uninstall

From an updated source checkout, run:

```bash
./uninstall-video-tags.sh
```

If the checkout is no longer available, run the copy installed with ReelTag:

```bash
~/.local/opt/reeltag/uninstall-video-tags.sh
```

The command is safe to repeat. It removes only known ReelTag application files,
the installed launcher and log, ReelTag desktop entries and icon, and the owned
native/Flatpak VLC extension files. It does not use `sudo`, does not recursively
delete the application directory, and leaves unrelated files in place. The
database, tags, backups, preferences, portable data directories, and any files
outside ReelTag's exact owned paths are preserved and are listed in the
command output. There is no option to delete user data.

## Windows and portable updates

To update either Windows or Linux portable ReelTag:

1. Close ReelTag and copy the existing `ReelTagData/` folder, or the legacy
   `ReeltagData/` folder, to a backup location. Do the same for VLC extension
   files if you customized them.
2. Extract the new release to a new folder. Do not overwrite the old package
   first.
3. Replace the new package's empty `ReelTagData/` with the populated old data
   directory, then run the new copy and confirm the library is visible.
4. Keep the old folder until the new library and playback paths have been
   verified. When a USB drive-letter or volume name changes, ReelTag can rebase
   saved paths by their file hashes; unrelated media still requires relinking.
5. To remove a portable copy, first make sure `ReelTagData/` has been preserved,
   then delete or archive the complete extracted folder manually.

Verify each downloaded archive before extraction. Compare the release's
`SHA256SUMS.txt` with the local result:

```powershell
(Get-FileHash .\ReelTag-Windows-x64.zip -Algorithm SHA256).Hash
```

```bash
sha256sum -c SHA256SUMS.txt
```

The build fails publication when the archive no longer matches its generated
sidecar hash. A matching release checksum detects a transfer or content mismatch
against the value published by GitHub; it is not independent signing or
publisher trust.

Portable installation never writes application files to the Windows registry or
Linux user-application directories. For VLC live tagging, copy
`VLC-extension/ReelTag.lua` only when desired and remove the old lowercase
`reeltag.lua` first.

## Windows release signing secrets

GitHub Actions repository secrets named `WINDOWS_SIGNING_CERTIFICATE` and
`WINDOWS_SIGNING_PASSWORD` are optional inputs to the Windows release workflow.
If both are present, the build signs and verifies the executable. If both are
absent, it produces and clearly labels an unsigned portable/source-available
artifact. If exactly one is present, the build fails instead of silently
downgrading. These settings do not affect running the source checkout, the Linux
installer, or a downloaded portable ZIP:

- `WINDOWS_SIGNING_CERTIFICATE` stores a base64-encoded, password-protected
  PKCS#12/PFX Authenticode certificate containing the ReelTag publisher
  certificate, its exportable private key, and required chain.
- `WINDOWS_SIGNING_PASSWORD` stores the PFX password.

GitHub stores these as encrypted repository configuration values that the
signing workflow can read; they must never be committed to source, copied into
logs, or printed.
A publicly trusted distribution requires a public CA code-signing certificate
issued to the verified ReelTag publisher identity. A non-exportable
hardware/HSM key is incompatible with the current PFX-based workflow and would
need a separate managed signing integration. SmartScreen reputation can take
time even after a valid signature.

## Portable builds

Build on the target operating system; Linux and Windows packages must be
created on their respective platforms.

```text
python -m pip install -r requirements-build.txt
python build-portable.py --require-ffmpeg --ffmpeg-dir "path/to/portable-ffmpeg"
```

The official CI jobs produce `ReelTag.exe` for Windows x64 and `ReelTag` for
Linux x64. The build script also supports macOS locally and creates a
`ReelTag.app`, but macOS is not currently published as a release artifact.
Keep the complete generated folder from `dist/` together on the USB drive,
including `tools/`, `_internal/`, `ReelTagData/`, and
`VLC-extension/ReelTag.lua`. When upgrading the portable VLC integration,
remove the old `reeltag.lua` before copying `ReelTag.lua` so VLC cannot load
both files as separate extensions.

The FFmpeg directory must provide the target operating system's `ffmpeg` and
`ffprobe` binaries plus any required `.dll` or `.dylib` dependencies. Linux
bundles require statically linked ELF binaries; the build rejects dynamically
linked system binaries. The CI-built static FFmpeg supports local files and
uses zlib but does not include network support or external-library codecs.
VLC is installed separately. Download tested archives from
[GitHub Releases](https://github.com/mealone1313/ReelTag/releases/latest).
Tagged Linux and Windows artifacts are built by
`.github/workflows/portable-builds.yml` and published by
`.github/workflows/publish-release.yml` only after a successful direct `v*`
tag build. CI builds and smoke-tests the Linux and Windows packages on their
target platforms. Both archives receive SHA-256 sidecars and a combined
`SHA256SUMS.txt` manifest; publication verifies those values first. The
Windows package includes explicit signed or unsigned status. The signing
secrets documented in [CONTRIBUTING.md](CONTRIBUTING.md) are optional, and a
partial configuration fails the build. The Linux package is built in a Fedora
45 container and targets Fedora 45 or newer. The Linux artifact includes the
FFmpeg and zlib licenses and FFmpeg source and configuration details.

Portable apps store their library in `ReelTagData/`. They can rebase saved USB
paths after a drive-letter or volume-name change by matching content hashes.
Legacy `ReeltagData/` libraries remain readable. External videos still require
relinking when their host path changes.

To update a portable app safely, extract the new release to a new folder, copy
`ReelTagData/` (or the legacy `ReeltagData/`) into it, then run the new copy and
confirm the library is visible before removing the old package. If the new
release already contains an empty `ReelTagData/`, preserve the folder contents
from the populated old release. Use **Data & about** to create a backup before
the first run after a major update. Uninstalling a portable release means
removing its extracted application folder only after separately backing up its
data folder; ReelTag never deletes that data during an update.

## Library workflow

1. Choose **Add videos** for selected files or **Add folder** to scan a folder
   recursively. Imports validate the full selection before committing it; a bad
   file cancels the batch without adding earlier files.
2. Select videos and use **Tag actions** to add or remove comma-separated tags.
   **Edit video tags** replaces the tags for one video.
3. Enter tags in **Search tags**:
   - Commas match any term.
   - `AND` requires every joined term, for example `comedy AND drama`.
   - **Search category** scopes results and tag suggestions to immediate
     parent-folder names.
4. Choose **Search** or press Enter. The results show thumbnails, count, and
   combined runtime when FFmpeg is available.
5. Choose a **Media player** in the sidebar and use **Play all** or **Add to
   playlist**. Use **Shuffle**, **Clear selection**, or **Remove from library**
   in the search results area.

Choose **Relink videos** to reconnect moved files or add unregistered videos.
Scans support `.mp4`, `.mov`, and `.mkv` case-insensitively and do not follow
symbolic links. Missing entries retain their tags when a content-hash match is
found. A moved file with no saved hash cannot be matched automatically.

### Keyboard and accessibility

- `Ctrl+O`: Add videos
- `Ctrl+Shift+O`: Add folder
- `Ctrl+F`: Focus tag search
- `Ctrl+R`: Refresh the library
- `Esc`: Clear the current result selection

The primary controls expose accessible names to screen readers. The table
supports multi-row keyboard selection, and the empty state provides an Add
videos action.

## VLC live tagging

Keep ReelTag open while VLC is playing a local video:

- Native/RPM VLC: restart VLC, then open **Tools → Plugins and extensions →
  Extensions → ReelTag**.
- VLC Flatpak: the installer places the extension in the Flatpak data
  directory. The Flatpak must have network permission for the local bridge.

**Save tags** replaces the current video's tags, while an empty value removes
all tags. Use **Reload tags** to discard unsaved edits and load the latest saved
tags. To update the extension, rerun the installer and restart both VLC and
ReelTag.

For **Add to playlist**, VLC or VLC (Flatpak) must already expose an accessible
running playlist. If no running playlist is available, use **Play all** first.

## Data and privacy

The normal Linux database is stored at:

```text
~/.local/share/reeltag/.video-tags.sqlite3
```

`$XDG_DATA_HOME/reeltag/.video-tags.sqlite3` is used when `XDG_DATA_HOME` is
set. Windows, macOS, and portable builds use their platform-specific app-data
directories.

The database stores paths, SHA-256 hashes, and tags. ReelTag does not copy media
contents or persist thumbnails. External players and operating systems may
maintain their own caches.

The exact active database path is also shown in **Data & about**. For a standard
Linux user install it is `$XDG_DATA_HOME/reeltag/.video-tags.sqlite3` or
`~/.local/share/reeltag/.video-tags.sqlite3` by default. On Windows, a normal
non-portable run uses `%APPDATA%\\ReelTag\\`; a portable package instead keeps
data in its adjacent `ReelTagData/` (or compatible `ReeltagData/`) folder.
Backups are stored in `backups/` next to the database.

Use **Data & about** to see the application version and exact database path,
create a backup, restore a `.sqlite3` backup, or open the data folder. Backups
are saved under `backups/` next to the database. ReelTag creates a pre-migration
backup before schema changes. A restore checks the backup's integrity and
schema and migrates a temporary copy first; only if that succeeds is the current
database preserved and replaced.

If ReelTag cannot open or validate the database, startup reports the path and
offers three explicit recovery choices: open the data folder, restore a backup,
or preserve the original and create a new empty library. Corrupt files and
SQLite sidecars are renamed rather than silently deleted or overwritten.

On Linux, rerun `install-video-tags.sh` from an updated checkout to update the
application without changing the database in the XDG data directory. The
installer never removes the library during an update. Use
`uninstall-video-tags.sh` for the supported uninstall command; it preserves the
library and all backups by design.

## Project structure

- `ReelTagQt.py` — PySide6 desktop frontend
- `reeltag_core.py` — database, search, relinking, media, and player integration
- `ReelTag.py` — compatibility launcher for existing scripts
- `launch-reeltag.sh` — Linux Qt launcher with error notification/logging
- `uninstall-video-tags.sh` — non-destructive Linux user uninstaller
- `requirements-qt.txt` — Qt frontend dependency
- `assets/` — source and platform-specific application icons
- `integrations/vlc/` — VLC live-tagging extension
- `build-portable.py` — native portable-package builder
- `install-video-tags.sh` — Linux user installer
- `tests/` — Python and Lua integration tests

## Development

Run the required validation from the repository root:

```bash
python3 -m unittest discover -s tests
python3 -m py_compile ReelTag.py ReelTagQt.py reeltag_core.py build-portable.py tests/*.py
bash -n install-video-tags.sh uninstall-video-tags.sh
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for focused contribution, testing, and
AI-assisted review requirements. Report suspected vulnerabilities privately as
described in [SECURITY.md](SECURITY.md).

CI installs FFmpeg, Lua, and VLC to exercise their integration tests. VLC must
run as a non-root user for its network integration test.
