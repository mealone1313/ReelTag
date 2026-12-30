import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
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

    def test_invalid_theme_preference_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            (directory / ReelTag.THEME_PREFERENCES_FILE).write_text(
                "not json", encoding="utf-8"
            )
            with mock.patch.object(ReelTag, "DB_DIR", directory):
                with self.assertRaisesRegex(RuntimeError, "appearance preference"):
                    ReelTag.load_dark_mode_preference()


class DatabaseRecoveryTests(unittest.TestCase):
    def test_schema_migration_creates_a_backup_first(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            db = Path(temporary_directory) / "tags.sqlite3"
            missing = Path(temporary_directory) / "missing.mp4"
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.executescript(
                    """
                    CREATE TABLE videos (path TEXT PRIMARY KEY);
                    CREATE TABLE video_tags (
                        video_path TEXT NOT NULL REFERENCES videos(path)
                            ON DELETE CASCADE,
                        tag TEXT NOT NULL COLLATE NOCASE,
                        PRIMARY KEY (video_path, tag)
                    );
                    """
                )
                connection.execute(
                    "INSERT INTO videos(path) VALUES (?)", (str(missing),)
                )
                connection.execute(
                    "INSERT INTO video_tags(video_path, tag) VALUES (?, ?)",
                    (str(missing), "saved"),
                )

            ReelTag.initialize_database(db)

            backups = ReelTag.list_database_backups(db)
            self.assertEqual(len(backups), 1)
            with closing(sqlite3.connect(backups[0])) as connection:
                columns = {
                    row[1] for row in connection.execute("PRAGMA table_info(videos)")
                }
            self.assertNotIn("file_hash", columns)
            self.assertEqual(
                ReelTag.get_video_tags(db, str(missing)),
                ["saved"],
            )

    def test_failed_schema_migration_rolls_back_and_can_retry(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            videos = [root / "one.mp4", root / "two.mp4"]
            for index, video in enumerate(videos):
                video.write_bytes(f"video {index}".encode())
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.execute("CREATE TABLE videos (path TEXT PRIMARY KEY)")
                connection.execute(
                    "CREATE TABLE video_tags (video_path TEXT NOT NULL, "
                    "tag TEXT NOT NULL COLLATE NOCASE, "
                    "PRIMARY KEY (video_path, tag))"
                )
                connection.executemany(
                    "INSERT INTO videos(path) VALUES (?)",
                    [(str(video),) for video in videos],
                )
            original_hash = ReelTag.hash_video_file
            calls = 0

            def fail_second(path: str) -> str:
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("hash failed")
                return original_hash(path)

            with mock.patch.object(ReelTag, "hash_video_file", side_effect=fail_second):
                with self.assertRaisesRegex(OSError, "hash failed"):
                    ReelTag.initialize_database(db)

            with closing(sqlite3.connect(db)) as connection:
                self.assertNotIn(
                    "file_hash",
                    {row[1] for row in connection.execute("PRAGMA table_info(videos)")},
                )

            ReelTag.initialize_database(db)
            self.assertEqual(
                ReelTag.get_library_video_count(db),
                2,
            )

    def test_corrupt_database_reset_preserves_original(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            db = Path(temporary_directory) / ".video-tags.sqlite3"
            original = b"not a sqlite database"
            db.write_bytes(original)

            with self.assertRaises(sqlite3.DatabaseError):
                ReelTag.initialize_database(db)
            self.assertEqual(db.read_bytes(), original)
            journal = Path(f"{db}-journal")
            journal.write_bytes(b"hot journal")

            preserved = ReelTag.reset_database_preserving_original(db)

            self.assertIsNotNone(preserved)
            self.assertEqual(preserved.read_bytes(), original)
            self.assertEqual(
                Path(f"{preserved}-journal").read_bytes(),
                b"hot journal",
            )
            self.assertTrue(db.is_file())
            self.assertEqual(ReelTag.get_library_video_count(db), 0)

    def test_restore_preserves_current_database_and_replaces_it(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            db = Path(temporary_directory) / "tags.sqlite3"
            video = Path(temporary_directory) / "video.mp4"
            video.write_bytes(b"video")
            ReelTag.initialize_database(db)
            ReelTag.add_video_tags(db, str(video), ["before"])
            backup = ReelTag.create_database_backup(db, "before-change")
            ReelTag.replace_video_tags(db, str(video), ["after"])

            ReelTag.restore_database_backup(db, backup)

            self.assertEqual(
                ReelTag.get_video_tags(db, str(video)),
                ["before"],
            )
            preserved = [
                path
                for path in db.parent.iterdir()
                if path.name.startswith(f"{db.name}.") and ".pre-restore" in path.name
            ]
            self.assertEqual(len(preserved), 1)

    def test_incompatible_restore_does_not_replace_working_database(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            video = root / "video.mp4"
            video.write_bytes(b"video")
            ReelTag.initialize_database(db)
            ReelTag.add_video_tags(db, str(video), ["keep"])
            unrelated = root / "unrelated.sqlite3"
            with closing(sqlite3.connect(unrelated)) as connection, connection:
                connection.execute("CREATE TABLE example (value TEXT)")
                connection.execute("INSERT INTO example VALUES ('not ReelTag')")

            with self.assertRaisesRegex(sqlite3.DatabaseError, "not a ReelTag library"):
                ReelTag.restore_database_backup(db, unrelated)

            self.assertEqual(ReelTag.get_video_tags(db, str(video)), ["keep"])
            self.assertFalse(
                any(".pre-restore" in path.name for path in root.iterdir())
            )

    def test_preserving_database_keeps_rollback_journal_with_it(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            db = Path(temporary_directory) / "tags.sqlite3"
            db.write_bytes(b"database")
            journal = Path(f"{db}-journal")
            journal.write_bytes(b"journal")

            preserved = ReelTag.preserve_database_files(db, "crashed")

            self.assertFalse(journal.exists())
            self.assertEqual(Path(f"{preserved}-journal").read_bytes(), b"journal")

    def test_incompatible_backup_leaves_current_library_selected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            original = db.read_bytes()
            backup = root / "other.sqlite3"
            for schema in (
                "CREATE TABLE notes (body TEXT)",
                "CREATE TABLE videos (title TEXT)",
                "CREATE TABLE videos (path TEXT PRIMARY KEY);"
                "CREATE TABLE video_tags (name TEXT)",
            ):
                with self.subTest(schema=schema):
                    backup.unlink(missing_ok=True)
                    with closing(sqlite3.connect(backup)) as connection:
                        connection.executescript(schema)

                    with self.assertRaises(sqlite3.DatabaseError):
                        ReelTag.restore_database_backup(db, backup)

                    self.assertEqual(db.read_bytes(), original)
                    self.assertEqual(list(root.glob("tags.sqlite3.*")), [])


class VideoTagEditingTests(unittest.TestCase):
    def test_cancellation_during_registration_rolls_back_batch(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            videos = [root / "first.mp4", root / "second.mp4"]
            for video in videos:
                video.write_bytes(video.name.encode())
            ReelTag.initialize_database(db)
            original_register = ReelTag._register_prepared_video

            for cancel_on in (1, 2):
                with self.subTest(cancel_on=cancel_on):
                    stop = threading.Event()
                    calls = []

                    def register_then_cancel(*args: object) -> str:
                        calls.append(args)
                        registered = original_register(*args)
                        if len(calls) == cancel_on:
                            stop.set()
                        return registered

                    with mock.patch.object(
                        ReelTag,
                        "_register_prepared_video",
                        side_effect=register_then_cancel,
                    ):
                        with self.assertRaises(ReelTag.ImportCancelled):
                            ReelTag.register_videos(db, list(map(str, videos)), stop)

                    self.assertEqual(ReelTag.get_library_video_count(db), 0)

    def test_tagging_overwritten_known_video_refreshes_its_hash(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            video = root / "video.mp4"
            video.write_bytes(b"before")
            ReelTag.initialize_database(db)
            ReelTag.add_video_tags(db, str(video), ["old"])
            video.write_bytes(b"after")

            ReelTag.add_video_tags(db, str(video), ["new"])

            with closing(sqlite3.connect(db)) as connection:
                hashes = connection.execute("SELECT file_hash FROM videos").fetchall()
            self.assertEqual(hashes, [(ReelTag.hash_video_file(str(video)),)])
            self.assertEqual(ReelTag.get_video_tags(db, str(video)), ["new", "old"])

    def test_batch_import_is_atomic_when_a_file_is_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            valid = root / "valid.mp4"
            missing = root / "missing.mp4"
            valid.write_bytes(b"valid")
            ReelTag.initialize_database(db)

            with self.assertRaisesRegex(FileNotFoundError, "missing.mp4"):
                ReelTag.register_videos(db, [str(valid), str(missing)])

            self.assertEqual(ReelTag.get_library_video_count(db), 0)

    def test_batch_import_cancellation_does_not_write_partial_results(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            first = root / "first.mp4"
            second = root / "second.mp4"
            first.write_bytes(b"first")
            second.write_bytes(b"second")
            ReelTag.initialize_database(db)
            stop = threading.Event()
            original_hash = ReelTag.hash_video_file

            def cancel_after_first(path: str, cancel: threading.Event) -> str:
                digest = original_hash(path, cancel)
                if Path(path) == first:
                    cancel.set()
                return digest

            with mock.patch.object(
                ReelTag, "hash_video_file", side_effect=cancel_after_first
            ):
                with self.assertRaises(ReelTag.ImportCancelled):
                    ReelTag.register_videos(db, [str(first), str(second)], stop)

            self.assertEqual(ReelTag.get_library_video_count(db), 0)

    def test_batch_import_cancellation_during_transaction_rolls_back(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            videos = [root / "first.mp4", root / "second.mp4"]
            for index, video in enumerate(videos):
                video.write_bytes(f"video {index}".encode())
            ReelTag.initialize_database(db)
            stop = threading.Event()
            original_register = ReelTag._register_prepared_video
            calls = 0

            def cancel_after_first(connection, path, file_hash):
                nonlocal calls
                calls += 1
                result = original_register(connection, path, file_hash)
                if calls == 1:
                    stop.set()
                return result

            with mock.patch.object(
                ReelTag,
                "_register_prepared_video",
                side_effect=cancel_after_first,
            ):
                with self.assertRaises(ReelTag.ImportCancelled):
                    ReelTag.register_videos(db, [str(video) for video in videos], stop)

            self.assertEqual(ReelTag.get_library_video_count(db), 0)

    def test_known_missing_video_can_be_tagged_without_hashing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            video = root / "video.mp4"
            video.write_bytes(b"video")
            ReelTag.initialize_database(db)
            ReelTag.add_video_tags(db, str(video), ["old"])
            video.unlink()

            with mock.patch.object(
                ReelTag,
                "hash_video_file",
                side_effect=AssertionError("known path was re-hashed"),
            ):
                ReelTag.add_video_tags(db, str(video), ["new"])

            self.assertEqual(ReelTag.get_video_tags(db, str(video)), ["new", "old"])

    def test_tagging_readable_registered_video_refreshes_changed_hash(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            video = root / "video.mp4"
            video.write_bytes(b"before")
            ReelTag.initialize_database(db)
            ReelTag.add_video_tags(db, str(video), ["old"])
            video.write_bytes(b"after")

            ReelTag.add_video_tags(db, str(video), ["new"])

            with closing(ReelTag.connect_database(db)) as connection:
                stored_hash = connection.execute(
                    "SELECT file_hash FROM videos WHERE path = ?", (str(video),)
                ).fetchone()[0]
            self.assertEqual(stored_hash, ReelTag.hash_video_file(str(video)))

    def test_mov_tags_are_searchable_without_modifying_video_or_copying_content(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            video = root / "clip.MOV"
            contents = (
                b"unique MOV video payload that must not be stored in the database"
            )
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
            self.assertEqual(
                {path.name for path in root.iterdir()}, {"clip.MOV", "tags.sqlite3"}
            )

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
            self.assertEqual(
                ReelTag.get_video_tags(database_path, str(video)), ["keep", "NEW"]
            )
            with (
                closing(ReelTag.connect_database(database_path)) as connection,
                connection,
            ):
                connection.execute(
                    "CREATE TRIGGER reject_bad_tag BEFORE INSERT ON video_tags "
                    "WHEN NEW.tag = 'bad' BEGIN SELECT RAISE(ABORT, 'bad tag'); END"
                )
            with self.assertRaises(sqlite3.IntegrityError):
                ReelTag.replace_video_tags(database_path, str(video), ["bad"])
            self.assertEqual(
                ReelTag.get_video_tags(database_path, str(video)), ["keep", "NEW"]
            )
            ReelTag.replace_video_tags(database_path, str(video), [])
            self.assertEqual(ReelTag.get_video_tags(database_path, str(video)), [])
            with self.assertRaisesRegex(ValueError, "not in the library"):
                ReelTag.replace_video_tags(database_path, str(root / "missing.mp4"), [])
