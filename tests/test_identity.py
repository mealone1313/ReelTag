import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import reeltag_core as ReelTag


class RegisterVideoTests(unittest.TestCase):
    def test_tags_follow_video_when_renamed_and_moved(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            database_path = root / "tags.sqlite3"
            ReelTag.initialize_database(database_path)

            old_path = root / "old-name.mp4"
            old_path.write_bytes(b"video content")
            ReelTag.add_video_tags(database_path, str(old_path), ["favorite"])

            new_path = root / "new-folder" / "new-name.mp4"
            new_path.parent.mkdir()
            old_path.rename(new_path)

            registered_path = ReelTag.register_video(database_path, str(new_path))

            self.assertEqual(registered_path, str(new_path.resolve()))
            self.assertEqual(
                ReelTag.search_videos(database_path, "favorite"),
                [(str(new_path.resolve()), "favorite")],
            )
            self.assertEqual(ReelTag.get_library_video_count(database_path), 1)

    def test_portable_library_rebases_after_drive_name_changes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            portable_root = root / "usb"
            database_path = portable_root / "ReelTagData" / "tags.sqlite3"
            old_path = root / "old-volume" / "Movies" / "clip.mp4"
            old_path.parent.mkdir(parents=True)
            old_path.write_bytes(b"portable video")
            ReelTag.initialize_database(database_path)
            ReelTag.add_video_tags(database_path, str(old_path), ["favorite"])

            new_path = portable_root / "Movies" / "clip.mp4"
            new_path.parent.mkdir(parents=True)
            old_path.rename(new_path)

            with mock.patch.object(ReelTag, "PORTABLE_DIR", portable_root):
                rebased = ReelTag.rebase_portable_library(database_path)

            self.assertEqual(rebased, 1)
            self.assertEqual(
                ReelTag.search_videos(database_path, "favorite"),
                [(str(new_path.resolve()), "favorite")],
            )

    def test_portable_data_directory_prefers_reeltag_compatibility_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            portable_root = Path(temporary_directory)
            legacy = portable_root / "ReeltagData"
            with mock.patch.object(ReelTag, "PORTABLE_DIR", portable_root):
                self.assertEqual(
                    ReelTag.default_data_directory(), portable_root / "ReelTagData"
                )
                legacy.mkdir()
                self.assertTrue(ReelTag.default_data_directory().samefile(legacy))
                (legacy / ".video-tags.sqlite3").touch()
                current = portable_root / "ReelTagData"
                if not current.exists():
                    current.mkdir()
                selected = ReelTag.default_data_directory()
                if current.samefile(legacy):
                    self.assertTrue(selected.samefile(legacy))
                else:
                    self.assertEqual(selected, legacy)
                (current / "current-preferences.json").touch()
                self.assertEqual(ReelTag.default_data_directory(), current)

    def test_data_directory_prefers_library_data_over_filesystem_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            current = root / "current"
            legacy = root / "legacy"
            current.mkdir()
            legacy.mkdir()
            (current / ".DS_Store").touch()
            (legacy / ".video-tags.sqlite3").touch()

            self.assertEqual(
                ReelTag.prefer_data_directory(current, legacy),
                legacy,
            )

            (current / ".reeltag-theme.json").touch()
            self.assertEqual(
                ReelTag.prefer_data_directory(current, legacy),
                current,
            )

            (legacy / ".video-tags.sqlite3").unlink()
            self.assertEqual(
                ReelTag.prefer_data_directory(current, legacy),
                current,
            )

    def test_data_directory_prefers_usable_directory_over_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            current = root / "current"
            legacy = root / "legacy"
            current.touch()
            legacy.mkdir()

            self.assertEqual(
                ReelTag.prefer_data_directory(current, legacy),
                legacy,
            )

            legacy.rmdir()
            legacy.touch()
            self.assertEqual(
                ReelTag.prefer_data_directory(current, legacy),
                current,
            )

    def test_data_directory_handles_unreadable_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            current = root / "current"
            legacy = root / "legacy"
            current.mkdir()
            legacy.mkdir()
            (current / "current-preferences.json").touch()
            (legacy / ".video-tags.sqlite3").touch()
            original_iterdir = Path.iterdir

            def unreadable_current(path: Path):
                if path == current:
                    raise PermissionError("directory is unreadable")
                return original_iterdir(path)

            with mock.patch.object(Path, "iterdir", unreadable_current):
                self.assertEqual(
                    ReelTag.prefer_data_directory(current, legacy),
                    legacy,
                )

    def test_portable_marker_accepts_legacy_filename(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            portable_root = Path(temporary_directory)
            executable = portable_root / "_internal" / "bin"
            executable.parent.mkdir()
            with (
                mock.patch.object(
                    ReelTag, "application_directory", return_value=executable
                ),
                mock.patch.dict(os.environ, {}, clear=True),
            ):
                self.assertIsNone(ReelTag.portable_directory())
                (portable_root / ".reeltag-portable").touch()
                self.assertEqual(ReelTag.portable_directory(), portable_root)
                (portable_root / ".reeltag-portable").unlink()
                (portable_root / ".ReelTag-portable").touch()
                self.assertEqual(ReelTag.portable_directory(), portable_root)

    def test_default_player_uses_macos_open_command(self) -> None:
        with mock.patch.object(ReelTag.sys, "platform", "darwin"):
            self.assertEqual(
                ReelTag.build_player_argv(None, ["/Volumes/USB/video.mp4"]),
                ["open", "/Volumes/USB/video.mp4"],
            )
