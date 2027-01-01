import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import reeltag_core as ReelTag


class RelinkSelectedVideoTests(unittest.TestCase):
    def test_unavailable_videos_show_status_and_saved_tags(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            present = root / "present.mp4"
            present.write_bytes(b"present")
            ReelTag.add_video_tags(db, str(present), ["present"])
            missing = root / "missing.mp4"
            missing.write_bytes(b"missing")
            ReelTag.add_video_tags(db, str(missing), ["favorite"])
            missing.unlink()
            no_hash = root / "no-hash.mp4"
            with closing(ReelTag.connect_database(db)) as connection, connection:
                connection.execute(
                    "INSERT INTO videos(path) VALUES (?)", (str(no_hash),)
                )
                connection.execute(
                    "INSERT INTO video_tags(video_path, tag) VALUES (?, ?)",
                    (str(no_hash), "saved"),
                )
            unavailable = ReelTag.get_unavailable_videos(db)
            self.assertEqual(
                set(unavailable),
                {
                    (str(missing), "favorite", "Missing"),
                    (str(no_hash), "saved", "Missing; no hash"),
                },
            )

    def test_only_selected_matching_missing_video_is_relinked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            old = root / "old.mp4"
            other = root / "other.mp4"
            old.write_bytes(b"first video")
            other.write_bytes(b"second video")
            ReelTag.add_video_tags(db, str(old), ["favorite"])
            ReelTag.add_video_tags(db, str(other), ["other"])
            moved = root / "moved.mp4"
            other_moved = root / "other-moved.mp4"
            old.rename(moved)
            other.rename(other_moved)
            unknown = root / "unknown.mp4"
            unknown.write_bytes(b"unrelated")

            result = ReelTag.relink_selected_videos(
                db, [str(moved), str(unknown)], threading.Event()
            )

            self.assertEqual(result.relinked, {str(old): str(moved)})
            self.assertEqual(result.unmatched, 1)
            self.assertEqual(result.errors, [])
            self.assertEqual(ReelTag.get_video_tags(db, str(moved)), ["favorite"])
            self.assertEqual(ReelTag.get_video_tags(db, str(other)), ["other"])
            self.assertEqual(ReelTag.get_library_video_count(db), 2)

    def test_existing_original_and_conflicting_destination_are_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            original = root / "original.mp4"
            original.write_bytes(b"original")
            ReelTag.add_video_tags(db, str(original), ["keep"])
            duplicate = root / "duplicate.mp4"
            duplicate.write_bytes(b"original")
            result = ReelTag.relink_selected_videos(
                db, [str(duplicate)], threading.Event()
            )
            self.assertEqual(result.skipped, 1)
            self.assertEqual(ReelTag.get_video_tags(db, str(original)), ["keep"])

            destination = root / "destination.mp4"
            destination.write_bytes(b"destination")
            ReelTag.add_video_tags(db, str(destination), ["different"])
            original.unlink()
            destination.write_bytes(b"original")
            result = ReelTag.relink_selected_videos(
                db, [str(destination)], threading.Event()
            )
            self.assertEqual(result.skipped, 1)
            self.assertEqual(ReelTag.get_video_tags(db, str(original)), ["keep"])
            self.assertEqual(
                ReelTag.get_video_tags(db, str(destination)), ["different"]
            )

    def test_missing_hash_and_file_errors_do_not_modify_library(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            missing = root / "missing.mp4"
            candidate = root / "candidate.mp4"
            candidate.write_bytes(b"video")
            with closing(ReelTag.connect_database(db)) as connection, connection:
                connection.execute(
                    "INSERT INTO videos(path) VALUES (?)", (str(missing),)
                )
                connection.execute(
                    "INSERT INTO video_tags(video_path, tag) VALUES (?, ?)",
                    (str(missing), "saved"),
                )
            result = ReelTag.relink_selected_videos(
                db, [str(candidate), str(root / "absent.mp4")], threading.Event()
            )
            self.assertEqual(result.unmatched, 1)
            self.assertEqual(len(result.errors), 1)
            self.assertEqual(ReelTag.get_video_tags(db, str(missing)), ["saved"])
            self.assertEqual(ReelTag.get_library_video_count(db), 1)

    def test_database_failure_rolls_back_relink(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            old = root / "old.mp4"
            old.write_bytes(b"video")
            ReelTag.add_video_tags(db, str(old), ["favorite"])
            moved = root / "moved.mp4"
            old.rename(moved)
            with closing(ReelTag.connect_database(db)) as connection, connection:
                connection.execute(
                    "CREATE TRIGGER reject_update BEFORE UPDATE ON videos "
                    "BEGIN SELECT RAISE(ABORT, 'relink rejected'); END"
                )
            result = ReelTag.relink_selected_videos(db, [str(moved)], threading.Event())
            self.assertEqual(result.relinked, {})
            self.assertEqual(len(result.errors), 1)
            self.assertEqual(ReelTag.get_video_tags(db, str(old)), ["favorite"])
            self.assertEqual(ReelTag.get_library_video_count(db), 1)

    def test_scan_folder_relinks_and_adds_nested_videos(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            old = root / "old.mp4"
            old.write_bytes(b"video")
            ReelTag.add_video_tags(db, str(old), ["favorite"])
            nested = root / "library" / "nested"
            nested.mkdir(parents=True)
            moved = nested / "new.mp4"
            old.rename(moved)
            unrelated = nested / "unrelated.mp4"
            unrelated.write_bytes(b"other")
            (nested / "not-video.txt").write_bytes(b"video")
            updates = []
            result = ReelTag.scan_folder_for_displaced_videos(
                db, root / "library", threading.Event(), updates.append
            )
            self.assertEqual(result.relinked, {str(old): str(moved)})
            self.assertEqual(result.added, [str(unrelated)])
            self.assertEqual(result.errors, [])
            self.assertEqual(ReelTag.get_video_tags(db, str(moved)), ["favorite"])
            self.assertEqual(ReelTag.get_library_video_count(db), 2)
            self.assertEqual(updates[0].phase, "checking")
            self.assertTrue(any(update.phase == "discovering" for update in updates))
            hashing = [update for update in updates if update.phase == "hashing"]
            self.assertEqual(hashing[0].completed, 0)
            self.assertEqual(hashing[-1].completed, 2)
            self.assertTrue(all(update.total == 2 for update in hashing))

    def test_multiple_selected_folders_only_and_overlapping_folders(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            folders = [root / name for name in ("cats", "dogs", "birds")]
            for folder in folders:
                folder.mkdir()
            old_paths = []
            new_paths = []
            for index, folder in enumerate(folders):
                old = root / f"old-{index}.mp4"
                old.write_bytes(f"video-{index}".encode())
                ReelTag.add_video_tags(db, str(old), [f"tag-{index}"])
                moved = folder / "moved.mp4"
                old.rename(moved)
                old_paths.append(old)
                new_paths.append(moved)
            nested = folders[0] / "nested"
            nested.mkdir()
            (nested / "unknown.mp4").write_bytes(b"unknown")
            (folders[0] / "bird-link.mp4").symlink_to(new_paths[2])
            updates = []
            result = ReelTag.scan_folders_for_displaced_videos(
                db,
                [folders[0], nested, folders[1], folders[0]],
                threading.Event(),
                updates.append,
            )
            self.assertEqual(
                result.relinked,
                {
                    str(old_paths[0]): str(new_paths[0]),
                    str(old_paths[1]): str(new_paths[1]),
                },
            )
            self.assertEqual(result.added, [str(nested / "unknown.mp4")])
            self.assertEqual(result.errors, [])
            self.assertEqual(ReelTag.get_video_tags(db, str(old_paths[2])), ["tag-2"])
            self.assertEqual(ReelTag.get_library_video_count(db), 4)
            self.assertEqual([u for u in updates if u.phase == "hashing"][-1].total, 3)

    def test_unavailable_selected_folder_reported_and_others_scanned(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            old = root / "old.mp4"
            old.write_bytes(b"video")
            ReelTag.add_video_tags(db, str(old), ["favorite"])
            folder = root / "videos"
            folder.mkdir()
            moved = folder / "moved.mp4"
            old.rename(moved)
            result = ReelTag.scan_folders_for_displaced_videos(
                db, [root / "unavailable", folder], threading.Event()
            )
            self.assertEqual(result.relinked, {str(old): str(moved)})
            self.assertEqual(len(result.errors), 1)
            self.assertIn("unavailable", result.errors[0])

    def test_selected_files_and_folders_are_scanned_once(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            folder = root / "selected"
            folder.mkdir()
            outside = root / "outside"
            outside.mkdir()
            originals = []
            destinations = []
            for index in range(3):
                old = root / f"old-{index}.mp4"
                old.write_bytes(f"video-{index}".encode())
                ReelTag.add_video_tags(db, str(old), [f"tag-{index}"])
                new = (folder if index == 0 else outside) / f"new-{index}.mp4"
                old.rename(new)
                originals.append(old)
                destinations.append(new)
            updates = []
            result = ReelTag.scan_folders_for_displaced_videos(
                db,
                [folder],
                threading.Event(),
                updates.append,
                [
                    destinations[0],
                    destinations[1],
                    destinations[1],
                    outside / "missing.mp4",
                ],
            )
            self.assertEqual(len(result.relinked), 2)
            self.assertEqual(len(result.errors), 1)
            self.assertEqual(
                ReelTag.get_video_tags(db, str(destinations[1])), ["tag-1"]
            )
            self.assertEqual(ReelTag.get_video_tags(db, str(originals[2])), ["tag-2"])
            self.assertEqual([u for u in updates if u.phase == "hashing"][-1].total, 2)

    def test_scan_only_hashes_mp4_mov_and_mkv_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            old = root / "old.mp4"
            old.write_bytes(b"mp4")
            ReelTag.add_video_tags(db, str(old), ["mp4"])
            moved = root / "moved.MP4"
            old.rename(moved)
            mov_old = root / "old.mov"
            mov_old.write_bytes(b"mov")
            ReelTag.add_video_tags(db, str(mov_old), ["mov"])
            mov_moved = root / "moved.MoV"
            mov_old.rename(mov_moved)
            file_old = root / "explicit.mov"
            file_old.write_bytes(b"another mov")
            ReelTag.add_video_tags(db, str(file_old), ["explicit"])
            outside = root / "outside"
            outside.mkdir()
            file_moved = outside / "explicit.MOV"
            file_old.rename(file_moved)
            mkv_old = root / "old.mkv"
            mkv_old.write_bytes(b"mkv")
            ReelTag.add_video_tags(db, str(mkv_old), ["mkv"])
            mkv_moved = root / "moved.mkv"
            mkv_old.rename(mkv_moved)
            explicit_mkv_old = root / "explicit.mkv"
            explicit_mkv_old.write_bytes(b"another mkv")
            ReelTag.add_video_tags(db, str(explicit_mkv_old), ["explicit mkv"])
            explicit_mkv_moved = outside / "explicit.MKV"
            explicit_mkv_old.rename(explicit_mkv_moved)
            other = root / "ignored.avi"
            other.write_bytes(b"avi")
            updates = []
            result = ReelTag.scan_folders_for_displaced_videos(
                db,
                [root],
                threading.Event(),
                updates.append,
                [other, file_moved, explicit_mkv_moved],
            )
            self.assertEqual(
                result.relinked,
                {
                    str(old): str(moved),
                    str(mov_old): str(mov_moved),
                    str(file_old): str(file_moved),
                    str(mkv_old): str(mkv_moved),
                    str(explicit_mkv_old): str(explicit_mkv_moved),
                },
            )
            self.assertEqual(len(result.errors), 1)
            self.assertIn("Only MP4, MOV, and MKV files", result.errors[0])
            self.assertEqual(ReelTag.get_video_tags(db, str(mov_moved)), ["mov"])
            self.assertEqual(ReelTag.get_video_tags(db, str(file_moved)), ["explicit"])
            self.assertEqual(ReelTag.get_video_tags(db, str(mkv_moved)), ["mkv"])
            self.assertEqual(
                ReelTag.get_video_tags(db, str(explicit_mkv_moved)), ["explicit mkv"]
            )
            self.assertEqual([u for u in updates if u.phase == "hashing"][-1].total, 5)

    def test_scan_adds_new_video_hashes_without_missing_entries(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            folder = root / "videos"
            folder.mkdir()
            nested = folder / "nested"
            nested.mkdir()
            videos = [
                folder / "one.mp4",
                nested / "two.mov",
                root / "three.MOV",
                nested / "four.mkv",
                root / "five.MKV",
            ]
            for index, video in enumerate(videos):
                video.write_bytes(f"new video {index}".encode())
            (folder / "ignored.avi").write_bytes(b"ignored")
            duplicate = folder / "duplicate.mp4"
            duplicate.write_bytes(videos[2].read_bytes())

            result = ReelTag.scan_folders_for_displaced_videos(
                db,
                [folder, nested],
                threading.Event(),
                files=[videos[2], videos[2], videos[4]],
            )

            self.assertEqual(set(result.added), {str(video) for video in videos})
            self.assertEqual(result.skipped, 1)
            self.assertEqual(result.errors, [])
            with closing(ReelTag.connect_database(db)) as connection:
                rows = dict(connection.execute("SELECT path, file_hash FROM videos"))
            self.assertEqual(
                rows,
                {str(video): ReelTag.hash_video_file(str(video)) for video in videos},
            )
            again = ReelTag.scan_folders_for_displaced_videos(
                db, [folder], threading.Event(), files=[videos[2], videos[4]]
            )
            self.assertEqual(again.added, [])
            self.assertEqual(again.skipped, 1)
            self.assertEqual(ReelTag.get_library_video_count(db), 5)
            another = folder / "another.MP4"
            another.write_bytes(b"another video")
            later = ReelTag.scan_folder_for_displaced_videos(
                db, folder, threading.Event()
            )
            self.assertEqual(later.added, [str(another)])
            self.assertEqual(ReelTag.get_library_video_count(db), 6)

    def test_scan_add_failures_and_cancellation_do_not_register_video(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            video = root / "new.MOV"
            video.write_bytes(b"new")
            stop = threading.Event()
            stop.set()
            cancelled = ReelTag.scan_folder_for_displaced_videos(db, root, stop)
            self.assertEqual(cancelled.added, [])
            self.assertEqual(ReelTag.get_library_video_count(db), 0)

            with mock.patch.object(
                ReelTag, "hash_video_file", side_effect=OSError("read failed")
            ):
                failed = ReelTag.scan_folder_for_displaced_videos(
                    db, root, threading.Event()
                )
            self.assertEqual(failed.added, [])
            self.assertIn("read failed", failed.errors[0])

            with closing(ReelTag.connect_database(db)) as connection, connection:
                connection.execute(
                    "CREATE TRIGGER reject_insert BEFORE INSERT ON videos "
                    "BEGIN SELECT RAISE(ABORT, 'insert rejected'); END"
                )
            failed = ReelTag.scan_folder_for_displaced_videos(
                db, root, threading.Event()
            )
            self.assertEqual(failed.added, [])
            self.assertIn("insert rejected", failed.errors[0])
            self.assertEqual(ReelTag.get_library_video_count(db), 0)

    def test_atomic_folder_import_rolls_back_on_later_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            folder = root / "videos"
            folder.mkdir()
            videos = [folder / "one.mp4", folder / "two.mp4"]
            for index, video in enumerate(videos):
                video.write_bytes(f"video {index}".encode())
            ReelTag.initialize_database(db)
            original_hash = ReelTag.hash_video_file
            calls = 0

            def fail_second(path: str, stop: threading.Event) -> str:
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("second file could not be read")
                return original_hash(path, stop)

            with mock.patch.object(ReelTag, "hash_video_file", side_effect=fail_second):
                result = ReelTag.scan_folders_for_displaced_videos(
                    db, [folder], threading.Event(), atomic=True
                )

            self.assertEqual(result.added, [])
            self.assertEqual(result.relinked, {})
            self.assertEqual(len(result.errors), 1)
            self.assertEqual(ReelTag.get_library_video_count(db), 0)

    def test_atomic_folder_import_hashes_before_locking_the_database(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            folder = root / "videos"
            folder.mkdir()
            for name in ("one.mp4", "two.mp4"):
                (folder / name).write_bytes(name.encode())
            ReelTag.initialize_database(db)
            original_hash = ReelTag.hash_video_file

            def hash_while_writing(path: str, stop: threading.Event) -> str:
                with closing(sqlite3.connect(db, timeout=0)) as other:
                    other.execute("BEGIN IMMEDIATE")
                    other.rollback()
                return original_hash(path, stop)

            with mock.patch.object(
                ReelTag, "hash_video_file", side_effect=hash_while_writing
            ):
                result = ReelTag.scan_folders_for_displaced_videos(
                    db, [folder], threading.Event(), atomic=True
                )

            self.assertEqual(result.errors, [])
            self.assertEqual(len(result.added), 2)

    def test_scan_does_not_add_changed_or_cancelled_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            video = root / "new.mp4"
            video.write_bytes(b"before")
            original_hash = ReelTag.hash_video_file

            def change_during_hash(path: str) -> str:
                digest = original_hash(path)
                video.write_bytes(b"after, with a different size")
                return digest

            with mock.patch.object(
                ReelTag, "hash_video_file", side_effect=change_during_hash
            ):
                result = ReelTag.scan_folder_for_displaced_videos(
                    db, root, threading.Event()
                )
            self.assertEqual(result.added, [])
            self.assertIn("changed while", result.errors[0])

            stop = threading.Event()

            def cancel_during_hash(path: str) -> str:
                digest = original_hash(path)
                stop.set()
                return digest

            with mock.patch.object(
                ReelTag, "hash_video_file", side_effect=cancel_during_hash
            ):
                result = ReelTag.scan_folder_for_displaced_videos(db, root, stop)
            self.assertEqual(result.added, [])
            self.assertEqual(result.errors, [])
            self.assertEqual(ReelTag.get_library_video_count(db), 0)

    def test_scan_reports_folder_errors_and_respects_cancellation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            old = root / "old.mp4"
            old.write_bytes(b"video")
            ReelTag.add_video_tags(db, str(old), ["favorite"])
            moved = root / "moved.mp4"
            old.rename(moved)
            stop = threading.Event()
            stop.set()
            result = ReelTag.scan_folder_for_displaced_videos(db, root, stop)
            self.assertEqual(result.relinked, {})
            self.assertEqual(ReelTag.get_video_tags(db, str(old)), ["favorite"])
            with self.assertRaises(NotADirectoryError):
                ReelTag.scan_folder_for_displaced_videos(
                    db, root / "absent", threading.Event()
                )
            error = PermissionError(13, "Permission denied", str(root / "private"))

            def failing_walk(folder, onerror):
                onerror(error)
                return iter(())

            with mock.patch.object(ReelTag.os, "walk", side_effect=failing_walk):
                result = ReelTag.scan_folder_for_displaced_videos(
                    db, root, threading.Event()
                )
            self.assertEqual(len(result.errors), 1)
            self.assertIn("Permission denied", result.errors[0])
