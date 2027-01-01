# Repository instructions

- Preserve the current desktop behavior and avoid unrelated refactors.
- Use the existing Qt, SQLite, and standard-library patterns.
- Keep media files outside the repository and database; only paths, hashes, and
  tags belong in the local library.
- Never add credentials, generated databases, portable builds, virtual
  environments, or user media metadata to the repository.
- Update `README.md` when user-visible controls or workflows change.
- Add focused tests for changed behavior.
- Validate Python with `python3 -m unittest discover -s tests` and
  `python3 -m py_compile ReelTag.py ReelTagQt.py reeltag_core.py build-portable.py tests/*.py`.
- Validate installer scripts with
  `bash -n install-video-tags.sh uninstall-video-tags.sh`.
