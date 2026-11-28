import tempfile
import unittest
import sqlite3
import shutil
import socket
import socketserver
import subprocess
import threading
import os
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import quote, unquote
from unittest import mock

import ReelTag


from test_support import require_tk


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
            database_path = portable_root / "ReeltagData" / "tags.sqlite3"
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

    def test_default_player_uses_macos_open_command(self) -> None:
        with mock.patch.object(ReelTag.sys, "platform", "darwin"):
            self.assertEqual(
                ReelTag.build_player_argv(None, ["/Volumes/USB/video.mp4"]),
                ["open", "/Volumes/USB/video.mp4"],
            )
