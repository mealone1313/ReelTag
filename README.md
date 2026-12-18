# Reeltag

<p align="center">
  <img src="assets/reeltag.png" alt="Reeltag" width="160">
</p>

Reeltag is a lightweight desktop video library for organizing local media with
searchable tags. It keeps only video paths, content hashes, and tags in a local
SQLite database; video files and thumbnail images are never copied into the
library.

## Highlights

- Search tags with OR, comma-separated terms, or `AND` matching.
- Filter a library by the parent-folder category of each video.
- Add, remove, edit, and relink tags when media files move.
- Generate thumbnails and combined runtimes with FFmpeg.
- Play the current result set in a supported media player.
- Save search-result playlists into a running VLC instance.
- Tag the currently playing local video through a VLC extension.
- Use theater and electric-dark themes; the selected appearance is saved.
- Open the main window at 1347×748 on displays that have enough room.
- Resize the window with fonts, controls, cards, tables, and spacing scaled
  proportionally from the 1347×748 design layout.
- Scroll the primary interface vertically or horizontally when the window is
  smaller than its content, keeping every control reachable.
- Build portable Windows and macOS packages for use from a USB drive.

## Appearance

The standard theater theme uses backdrop `#2F040E`, mahogany `#4E1B1D`,
champagne text `#FFFFD3`, gold `#FFB800`, theater pink `#FF69B4`, and
deep-shadow panels `#120305`.

Dark mode uses deep navy-black `#000510`, blue-black frames `#1F1F2E`,
light-blue text `#ADD8E6`, electric blue `#00FFFF`, magenta `#FF1493`, and
deep-sky selection `#00BFFF`. Use **Dark mode** at the bottom of the window to
switch themes; the choice is saved for the next launch.

The PySide6 frontend uses a separate cinematic preview palette: near-black
`#0B0B0C` backgrounds, charcoal panels, curtain-red primary actions
`#C22E2E`, brass `#E2B44B`, and projector-blue accents `#4EA8DE`. Its large
typography uses 22pt body text, 24pt section headings, 41pt branding, and 44pt
page titles.

## Requirements

- Python 3.10 or newer
- Tkinter for the original frontend, or PySide6 for the optional Qt frontend
- FFmpeg and `ffprobe` for thumbnails and duration totals
- VLC for live tagging and running-playlist integration

FFmpeg and VLC are optional for the core library workflow. Features that depend
on unavailable tools are disabled or reported by the app.

## Optional PySide6 frontend

An in-development parallel Qt frontend is available without replacing the
original Tkinter application. Run the install with the same Python interpreter
used to launch the frontend:

```bash
python3 -m pip install -r requirements-qt.txt
python3 ReelTagQt.py
```

Both frontends use the same database, tags, and local media paths. The Qt
frontend currently provides library search, thumbnails, tagging, video
import/removal, playback, running-playlist integration, folder relinking,
themes, and VLC live tagging. Right-clicking one or more result rows and choosing
**Play selected** plays all currently selected videos. Do not run destructive
database actions from both windows at the same time.

## Linux installation

From the project directory, run:

```bash
./install-video-tags.sh
```

The installer checks for Tkinter and FFmpeg. It can install missing packages with
`apt`, `dnf`, `zypper`, or `pacman` after confirmation. If VLC is available, the
installer also installs the live-tagging extension.

Reeltag is installed as `~/.local/opt/reeltag/reeltag.py` with a desktop entry
in the user applications menu. Restart VLC after installation. Run the
installer again from an updated checkout to update the app and integration.
When PySide6 is installed, the installer also adds a separate **Reeltag Qt**
launcher that opens `ReelTagQt.py`; the existing Tkinter launcher remains
unchanged. The launcher remembers the exact Python interpreter and import path
that had PySide6 during installation, so the desktop environment cannot select
a different Python or lose custom user-site packages. If the system has a
Desktop folder, the installer also adds a clickable **Reeltag Qt** shortcut
there. The launcher replaces
`~/reeltag-launch.log` on each attempt, so the file contains only the latest
startup result, and shows a desktop notification if startup fails.

## Portable builds

Build on the target operating system; Windows and macOS packages cannot be
cross-compiled from Linux.

```text
python -m pip install -r requirements-build.txt
python build-portable.py --require-ffmpeg --ffmpeg-dir "path/to/portable-ffmpeg"
```

A Windows build creates `Reeltag.exe`; a macOS build creates `Reeltag.app`.
Keep the complete generated folder from `dist/` together on the USB drive,
including `tools/`, `_internal/`, `ReeltagData/`, and
`VLC-extension/reeltag.lua`.

The FFmpeg directory must provide the target operating system's `ffmpeg` and
`ffprobe` binaries plus any required `.dll` or `.dylib` dependencies. VLC is
installed separately. macOS builds require `dylibbundler` to bundle FFmpeg
libraries. Tagged Windows and macOS artifacts are also produced by
`.github/workflows/portable-builds.yml`.

Portable apps store their library in `ReeltagData/`. They can rebase saved USB
paths after a drive-letter or volume-name change by matching content hashes.
External videos still require relinking when their host path changes.

## Library workflow

1. Choose **Add videos** and select video files or browse a folder.
2. Select videos and use **Tag actions** to add or remove comma-separated tags.
   **Edit video tags** replaces the tags for one video.
3. Enter tags in **Search tags**:
   - Commas match any term.
   - `AND` requires every joined term, for example `comedy AND drama`.
   - **Search category** scopes results and tag suggestions to immediate
     parent-folder names.
4. Choose **Search** or press Enter. The results show thumbnails, count, and
   combined runtime when FFmpeg is available.
5. Use **Shuffle**, **Play all**, or **Add to playlist**.

Choose **Relink videos** to reconnect moved files or add unregistered videos.
Scans support `.mp4`, `.mov`, and `.mkv` case-insensitively and do not follow
symbolic links. Missing entries retain their tags when a content-hash match is
found. A moved file with no saved hash cannot be matched automatically.

## VLC live tagging

Keep Reeltag open while VLC is playing a local video:

- Native/RPM VLC: restart VLC, then open **Tools → Plugins and extensions →
  Extensions → Reeltag**.
- VLC Flatpak: the installer places the extension in the Flatpak data
  directory. The Flatpak must have network permission for the local bridge.

**Save tags** replaces the current video's tags, while an empty value removes
all tags. Use **Reload tags** to discard unsaved edits and load the latest saved
tags. To update the extension, rerun the installer and restart both VLC and
Reeltag.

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

The database stores paths, SHA-256 hashes, and tags. Reeltag does not copy media
contents or persist thumbnails. External players and operating systems may
maintain their own caches.

## Project structure

- `ReelTag.py` — desktop application, database, search, and player integration
- `ReelTagQt.py` — optional parallel PySide6 desktop frontend
- `launch-reeltag-qt.sh` — Linux Qt launcher with error notification/logging
- `requirements-qt.txt` — optional Qt frontend dependency
- `assets/` — source and platform-specific application icons
- `integrations/vlc/` — VLC live-tagging extension
- `build-portable.py` — native portable-package builder
- `install-video-tags.sh` — Linux user installer
- `tests/` — Python and Lua integration tests

## Development

Run the required validation from the repository root:

```bash
python3 -m unittest discover -s tests
python3 -m py_compile ReelTag.py ReelTagQt.py build-portable.py tests/*.py
bash -n install-video-tags.sh
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for focused contribution, testing, and
AI-assisted review requirements. Report suspected vulnerabilities privately as
described in [SECURITY.md](SECURITY.md).
