# Changelog

All notable changes to this project are documented here, following
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Authenticode signing and verification for tagged Windows releases.
- Light and dark interface screenshots using generated sample data.
- CI workflow running tests and syntax checks on pushes and pull requests.
- Issue and pull request templates.
- README links and first-run instructions for released Linux and Windows packages.
- Ruff lint and formatting checks for development and CI.

### Changed
- Moved media-player and playback controls to the sidebar, and selection and
  shuffle controls to the search results card.
- CI tests Python 3.10 and runs the FFmpeg, Lua, and VLC integration tests.
- Linux and Windows portable packages are smoke-tested on their target platforms.
- Linux portable builds require statically linked FFmpeg and ffprobe binaries.
- Linux portable builds are produced on Ubuntu 22.04 and smoke-tested without
  inheriting the build runner's shared-library paths.
- Document that the desktop application runs from source rather than `pip install .`.

### Removed
- Incomplete Python package metadata that installed only the backend.
