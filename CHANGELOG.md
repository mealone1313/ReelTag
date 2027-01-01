# Changelog

All notable changes to this project are documented here, following
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Safe, repeatable `uninstall-video-tags.sh` for the supported Linux user
  install, preserving databases, backups, settings, portable data, and
  unrelated files.
- Optional Windows Authenticode signing with explicit unsigned
  portable/source-available status, partial-secret failure, SHA-256 sidecars,
  and verified release checksum manifests.
- Canonical **ReelTag** spelling across the UI, documentation, portable artifact
  names, and internal extension and launcher filenames, with legacy data and
  installation paths retained through compatibility handling.
- Authenticode signing and verification for tagged Windows releases.
- Light and dark interface screenshots using generated sample data.
- CI workflow running tests and syntax checks on pushes and pull requests.
- Issue and pull request templates.
- README links and first-run instructions for released Linux and Windows packages.
- Ruff lint and formatting checks for development and CI.
- Cancellable atomic multi-file imports, recursive Add folder scanning, tag
  completion, combined-runtime results, and keyboard shortcuts.
- Database integrity checks, pre-migration backups, manual backup/restore, and
  non-destructive startup recovery from corrupt or inaccessible libraries.
- Windows drive-letter file URI handling for VLC, MPRIS, playback, and live
  tagging.

### Changed
- Moved media-player and playback controls to the sidebar, and selection and
  shuffle controls to the search results card.
- CI tests Python 3.10 and runs the FFmpeg, Lua, and VLC integration tests.
- Linux and Windows portable packages are smoke-tested on their target platforms.
- Linux portable builds require statically linked FFmpeg and ffprobe binaries.
- Linux portable builds are produced on Fedora 45 and smoke-tested without
  inheriting the build runner's shared-library paths.
- Document that the desktop application runs from source rather than `pip install .`.

### Removed
- Incomplete Python package metadata that installed only the backend.

### Fixed
- Preserve populated legacy portable data when a new package contains an empty
  canonical data directory, retain the existing desktop-file ID across
  upgrades, and avoid duplicate renamed VLC extensions.
- Target tagged GitHub Release commands explicitly at the source repository.
- Show the complete existing library on startup and provide a clear Add videos
  empty state.
- Allow tags to be added to known missing files without re-registering or
  re-hashing unavailable media.
