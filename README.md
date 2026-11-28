# Reeltag

Reeltag is a desktop app for organizing a video library with searchable tags.
It stores video paths and tags in SQLite; it does not move or copy your video
files.

## Requirements

- Python 3 with Tkinter
- FFmpeg (`ffmpeg` and `ffprobe`) for video thumbnails and runtime summaries
- VLC for the live-tagging extension and running-playlist controls

VLC and FFmpeg are optional for launching the basic app, but their features
will not be available if they are missing.

## Plug-and-play USB packages

Do not copy this source checkout and expect it to run on another computer:
Python and Tkinter from one operating system cannot be reused on another.
Instead, build one native package on a Windows computer and one on a Mac:

```text
python -m pip install -r requirements-build.txt
python build-portable.py --require-ffmpeg --ffmpeg-dir "path/to/portable-ffmpeg"
```

Run the build script on both target operating systems. A Windows build produces
`Reeltag.exe`; a macOS build produces `Reeltag.app`. Copy each complete generated
folder from `dist/` to the USB drive. Do not separate the executable from
`tools/`, the `_internal/` runtime, `ReeltagData/`, or the other files in its
folder.

The package stores its SQLite library in `ReeltagData` on the USB drive. If the
drive gets a different Windows drive letter or macOS volume name, Reeltag
reconnects registered videos that remain at the same relative location on the
USB drive by checking their saved content hashes. Videos stored outside the USB
drive still require **Scan for displaced videos…** when their host path changes.

For full functionality, the FFmpeg directory must contain portable
`ffmpeg`/`ffprobe` binaries for the target OS (and their `.dll` or `.dylib`
dependencies when applicable). Omit `--require-ffmpeg` only when thumbnails and
runtime totals may be unavailable. Install VLC separately on each computer for
playback and copy the included `VLC-extension/reeltag.lua` into that computer's
VLC Lua extensions directory for live tagging.

### What is still required on each computer

- **Windows:** A 64-bit package needs a 64-bit Windows version. Windows SmartScreen
  may show an unsigned-app warning; installation is not needed. VLC is optional.
- **macOS:** Build separate Intel and Apple Silicon packages if one universal
  build is not created. Gatekeeper may require Control-click → Open the first
  time because the app is not currently signed or notarized. VLC is optional.
- **Both:** Python and Tkinter are bundled by PyInstaller. The optional FFmpeg
  tools and their runtime libraries must be supplied as portable binaries, and
  video-codec support still depends on those tools or the separately installed
  media player.

The current project cannot produce both native bundles from Linux: Windows
executables and macOS app bundles must be compiled on matching build machines.
macOS builds also require `dylibbundler`; the automated workflow installs it
and embeds FFmpeg's dynamic libraries so Homebrew is not required on the USB
target computer.
Use an exFAT-formatted USB drive if the same drive must be writable from both
Windows and macOS.

## Install

From the project directory, run:

```bash
./install-video-tags.sh
```

The installer checks for Tkinter and the optional FFmpeg tools. If either is
missing, it offers to install the appropriate packages using `apt`, `dnf`,
`zypper`, or `pacman`; system package installation requires your confirmation
and may ask for your password. You can decline and install dependencies
yourself. If your distribution is not detected, install Python 3 with Tkinter
before running the installer.

The installer places the application in `~/.local/opt/reeltag`, creates a
desktop-menu entry with a matching Reeltag icon, and installs the VLC tagging
integration when VLC is detected. Restart VLC after installing its integration.
Then launch **Reeltag** from the applications menu. To update an existing
installation, run the installer again from the updated project directory and
restart Reeltag.

FFmpeg provides thumbnail previews; Reeltag streams each generated thumbnail
directly into memory and does not save thumbnail image files. `ffprobe` is used
to calculate the total runtime of search results.

Reeltag does not copy video contents or save preview images to its database.
The database does store paths, content hashes, and tags on the computer. Images
are held in memory while displayed; the operating system may write memory to
swap, and external media players can have their own caches. Existing videos
remain wherever you keep them, including on the computer if stored there.

## Use the library

1. Open Reeltag and choose **Add videos to library…**.
2. Select videos (including `.mov` and `.mkv` files) or choose a current video. Enter tags separated by commas in
   the tag field, then use **Tag actions** to add or remove them. These actions
   apply to all selected videos, or to the current video if none are selected.
   Choose **Edit video tags** to replace the tags on one video; clear the
   dialog to remove all its tags.
3. Search tags in the **Search tags** field:
   - Separate terms with commas to match videos with **any** of the terms.
   - Join terms with `AND` to require **all** terms. For example:
     `comedy AND drama`.
4. Select **Search** or press Enter. Matching videos appear in the results
   table, with thumbnails when FFmpeg is available. The table shows the result
   count and combined runtime as well.
5. Use **Shuffle results** to randomize the current results table, or **Play all
   displayed videos** to play its contents in the displayed order.

In the video picker, choose **Browse…** to view the videos and subfolders in a
folder. Select files and choose **Choose this file** to display only those
videos, or choose **Choose this folder** to display all its videos.
Double-click a subfolder to open it. Select videos in the results and choose
**Remove selected videos** to remove them from the results, or **Clear** to
empty the results. Type part of a filename in **File name** to filter videos,
ignoring case. Selections remain selected when filtered out; **Select all**
applies to the visible results. Clearing the filter shows all videos in the
folder again.

Use **Clear** to clear the search and its imported-video filter. The database
and tags are stored in `~/.local/share/reeltag/.video-tags.sqlite3` (or
`$XDG_DATA_HOME/reeltag/.video-tags.sqlite3` when `XDG_DATA_HOME` is set).

Tags are associated with a video's content, not its filename or folder. If you
rename or move a video, choose the file at its new location with **Add videos
to library…**. Reeltag matches its content hash, carries over the tags, and
updates the library path. If the file's contents have changed, Reeltag treats
it as a different video.

To reconnect moved videos and add new videos, choose **Scan for
displaced videos…**, use **Browse files…** to select individual MP4, MOV, or MKV videos
and/or **Add folder…** to choose folders. In the folder browser, use Ctrl or
Shift to select multiple folders, then choose **Add selected folders**; use
**Add current folder** to queue the folder you are browsing. Choose **Scan
folders** to start. Use **Remove selected** to remove entries from the queue.
Reeltag scans only `.mp4`, `.mov`, and `.mkv` files (case-insensitively, including
`.MOV` and `.MKV`) among the selected
videos and in the selected folders and their
subfolders in the background, without following symbolic links found inside
them. The scan runs only when requested; it does not
run at startup. Choose folders that contain the videos' new locations. Large
folders and videos can take time to scan.

While scanning, a progress window shows folder discovery followed by the
number of video files checked. You can cancel; the current file finishes
first, and any videos already reconnected or added remain in the library.

Matching missing entries are updated with their tags preserved. Previously
unregistered files are added with their content hashes. Duplicate content whose
existing path still exists, and files whose new path conflicts with another
entry, are left alone. After the scan, the results list
shows only entries still missing or inaccessible, with their saved paths, tags,
and location status. An inaccessible path may mean a drive is disconnected or
access is denied, rather than that a file has moved.

**Missing; no hash** means an older entry has no saved content hash and cannot
be matched automatically. Keep your database backup and add the relocated
video as a new entry, then copy its tags from the missing entry.

Reeltag opens its windows sized for their controls when the screen allows.
On smaller displays or after resizing a window, use the page scrollbars to
reach any controls that do not fit. The results list and picker lists have
their own vertical scrollbars. Each scrollbar's draggable thumb reflects the
visible fraction of its content, with a minimum size for usability.

Old versions may have left saved thumbnails in `.video-tags-thumbnails`
directories; the current version neither uses nor removes those existing files.

## Live tagging

Keep Reeltag open while tagging so the player can send tags to its local
tagging bridge. The extension loads the currently playing video's existing
tags into its text field, or leaves it empty for an untagged video. Edit tags
separated by commas and choose **Save tags**; removing a tag from the field
removes it from the video, and saving an empty field removes all tags. The
field reloads when playback changes to another video; use **Reload tags** to
discard unsaved edits and retrieve the latest tags.

- **VLC (RPM/native):** Restart VLC, then open **Tools → Plugins and extensions
  → Extensions → Reeltag**.
- **VLC Flatpak:** The installer places the extension in the Flatpak's VLC data
  directory. Restart VLC and open the same Extensions menu. The Flatpak needs
  network access to connect to Reeltag's local bridge.
Live tagging currently supports local video files.
After updating Reeltag, run the installer again and restart VLC to update the
extension. Restart Reeltag as well so the updated bridge is available.
If VLC cannot connect, check that Reeltag is open and that its status bar says
the live tag bridge is ready. If the bridge is unavailable, the status bar
shows the error; close another Reeltag instance using the bridge or resolve the
reported port conflict. For VLC Flatpak, also check its network permission.

## Add results to a running playlist

Choose **VLC** or **VLC (Flatpak)** in the media-player selector, then select
**Add results to playlist**. Reeltag appends the current results to an
accessible running VLC playlist and skips videos already present. This action
does not start another player instance. If Reeltag cannot access the running
playlist, use **Play all displayed videos** to start playback through Reeltag
first, then try adding results again.

## Project files

- `ReelTag.py` — desktop application, database, search, and player
  integration
- `assets/` — app icon (`reeltag.png`), Windows icon, and editable SVG artwork
- `integrations/vlc/` — VLC live-tagging script
- `install-video-tags.sh` — user-level installer
- `tests/` — Python and VLC integration tests
- `tags and thumbnails/.video-tags.sqlite3` — older library recovery copy;
  it is not automatically synchronized with the active library

Run the tests from the project directory with:

```bash
python3 -m unittest discover -s tests
```
