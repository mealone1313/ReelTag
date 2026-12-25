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

import reeltag_core as ReelTag


class AppearancePreferenceTests(unittest.TestCase):
    def test_dark_mode_preference_round_trips(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            with mock.patch.object(ReelTag, "DB_DIR", directory):
                self.assertFalse(ReelTag.load_dark_mode_preference())
                ReelTag.save_dark_mode_preference(True)
                self.assertTrue(ReelTag.load_dark_mode_preference())
                ReelTag.save_dark_mode_preference(False)
                self.assertFalse(ReelTag.load_dark_mode_preference())

    def test_font_size_preference_round_trips_and_preserves_theme(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            with mock.patch.object(ReelTag, "DB_DIR", directory):
                self.assertEqual(
                    ReelTag.load_font_size_preference(),
                    ReelTag.DEFAULT_FONT_SIZE_PT,
                )
                ReelTag.save_dark_mode_preference(True)
                ReelTag.save_font_size_preference(ReelTag.MIN_FONT_SIZE_PT)
                self.assertTrue(ReelTag.load_dark_mode_preference())
                self.assertEqual(
                    ReelTag.load_font_size_preference(),
                    ReelTag.MIN_FONT_SIZE_PT,
                )
                ReelTag.save_font_size_preference(ReelTag.MAX_FONT_SIZE_PT)
                self.assertEqual(
                    ReelTag.load_font_size_preference(),
                    ReelTag.MAX_FONT_SIZE_PT,
                )

    def test_invalid_font_size_preference_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            (directory / ReelTag.THEME_PREFERENCES_FILE).write_text(
                '{"font_size": 99}', encoding="utf-8"
            )
            with mock.patch.object(ReelTag, "DB_DIR", directory):
                with self.assertRaisesRegex(RuntimeError, "font size"):
                    ReelTag.load_font_size_preference()

    def test_font_size_preference_rejects_values_outside_supported_range(self) -> None:
        with self.assertRaises(ValueError):
            ReelTag.save_font_size_preference(ReelTag.MIN_FONT_SIZE_PT - 1)
        with self.assertRaises(ValueError):
            ReelTag.save_font_size_preference(ReelTag.MAX_FONT_SIZE_PT + 1)

    def test_invalid_theme_preference_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            (directory / ReelTag.THEME_PREFERENCES_FILE).write_text(
                "not json", encoding="utf-8"
            )
            with mock.patch.object(ReelTag, "DB_DIR", directory):
                with self.assertRaisesRegex(RuntimeError, "appearance preference"):
                    ReelTag.load_dark_mode_preference()


class VideoTagEditingTests(unittest.TestCase):
    def test_mov_tags_are_searchable_without_modifying_video_or_copying_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            video = root / "clip.MOV"
            contents = b"unique MOV video payload that must not be stored in the database"
            video.write_bytes(contents)
            ReelTag.initialize_database(db)

            ReelTag.add_video_tags(db, str(video), ["favorite", "travel"])
            self.assertEqual(
                ReelTag.search_videos(db, "favorite"),
                [(str(video.resolve()), "favorite, travel")],
            )
            ReelTag.replace_video_tags(db, str(video), ["edited"])
            self.assertEqual(ReelTag.get_video_tags(db, str(video)), ["edited"])
            self.assertEqual(video.read_bytes(), contents)
            self.assertNotIn(contents, db.read_bytes())
            self.assertEqual({path.name for path in root.iterdir()}, {"clip.MOV", "tags.sqlite3"})

    def test_parent_folder_categories_scope_shared_tags(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            sports_video = root / "Sports" / "one.mp4"
            music_video = root / "Music" / "two.mp4"
            music_video_only = root / "Music" / "three.mp4"
            for video in (sports_video, music_video, music_video_only):
                video.parent.mkdir(parents=True, exist_ok=True)
                video.write_bytes(video.name.encode())

            ReelTag.initialize_database(db)
            ReelTag.add_video_tags(db, str(sports_video), ["jump", "outdoor"])
            ReelTag.add_video_tags(db, str(music_video), ["jump", "live"])
            ReelTag.add_video_tags(db, str(music_video_only), ["concert"])

            self.assertEqual(ReelTag.get_video_categories(db), ["Music", "Sports"])
            self.assertEqual(
                ReelTag.get_category_tags(db, "Sports"), ["jump", "outdoor"]
            )
            self.assertEqual(
                ReelTag.get_category_tags(db, "music"), ["concert", "jump", "live"]
            )
            self.assertEqual(
                ReelTag.get_category_tags(db, "sport"), ["jump", "outdoor"]
            )
            self.assertEqual(
                ReelTag.search_videos(db, "jump", "Sports"),
                [(str(sports_video.resolve()), "jump, outdoor")],
            )
            self.assertEqual(
                ReelTag.search_videos(db, category="music"),
                [
                    (str(music_video_only.resolve()), "concert"),
                    (str(music_video.resolve()), "jump, live"),
                ],
            )
            self.assertEqual(
                ReelTag.search_videos(db, "jump", "spo"),
                [(str(sports_video.resolve()), "jump, outdoor")],
            )
            self.assertEqual(
                ReelTag.filter_videos_by_category(
                    [(str(sports_video), "jump"), (str(music_video), "jump")],
                    "SPORTS",
                ),
                [(str(sports_video), "jump")],
            )

    def test_replace_tags_and_clear_them(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            database_path = root / "tags.sqlite3"
            video = root / "video.mp4"
            video.write_bytes(b"video")
            ReelTag.initialize_database(database_path)
            ReelTag.add_video_tags(database_path, str(video), ["old", "keep"])

            ReelTag.replace_video_tags(
                database_path, str(video), [" keep ", "NEW", "new", ""]
            )
            self.assertEqual(ReelTag.get_video_tags(database_path, str(video)), ["keep", "NEW"])
            with closing(ReelTag.connect_database(database_path)) as connection, connection:
                connection.execute(
                    "CREATE TRIGGER reject_bad_tag BEFORE INSERT ON video_tags "
                    "WHEN NEW.tag = 'bad' BEGIN SELECT RAISE(ABORT, 'bad tag'); END"
                )
            with self.assertRaises(sqlite3.IntegrityError):
                ReelTag.replace_video_tags(database_path, str(video), ["bad"])
            self.assertEqual(ReelTag.get_video_tags(database_path, str(video)), ["keep", "NEW"])
            ReelTag.replace_video_tags(database_path, str(video), [])
            self.assertEqual(ReelTag.get_video_tags(database_path, str(video)), [])
            with self.assertRaisesRegex(ValueError, "not in the library"):
                ReelTag.replace_video_tags(database_path, str(root / "missing.mp4"), [])
