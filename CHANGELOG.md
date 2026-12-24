# Changelog

All notable changes to this project are documented here, following
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- CI workflow running tests and syntax checks on pushes and pull requests.
- Issue and pull request templates.

### Changed
- CI tests Python 3.10 and runs the FFmpeg, Lua, and VLC integration tests.
- Linux and Windows portable packages are smoke-tested on their target platforms.
- Linux portable builds require statically linked FFmpeg and ffprobe binaries.
- Document that the desktop application runs from source rather than `pip install .`.

### Removed
- Incomplete Python package metadata that installed only the backend.
