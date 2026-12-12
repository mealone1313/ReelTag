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

    def test_tag_actions_menu_and_callbacks(self) -> None:
        tk = require_tk(self)
        from tkinter import messagebox, simpledialog, ttk

        try:
            probe = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        probe.destroy()

        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            database_path = directory / "tags.sqlite3"
            videos = [directory / "one.mov", directory / "two.mp4"]
            ReelTag.initialize_database(database_path)
            for index, video in enumerate(videos):
                video.write_bytes(f"video {index}".encode())
                ReelTag.add_video_tags(database_path, str(video), ["seed"])
            initialize = ReelTag.initialize_database

            def exercise(root: tk.Tk) -> None:
                errors = []
                root.report_callback_exception = lambda *args: errors.append(args)
                try:
                    root.update()

                    def descendants(widget: tk.Misc) -> list[tk.Misc]:
                        return [
                            child
                            for item in widget.winfo_children()
                            for child in [item, *descendants(item)]
                        ]

                    widgets = descendants(root)
                    button = next(
                        widget for widget in widgets
                        if isinstance(widget, ttk.Button)
                        and widget.cget("text") == "Tag actions ▾"
                    )
                    menu = next(widget for widget in widgets if isinstance(widget, tk.Menu))
                    tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
                    entries = [widget for widget in widgets if isinstance(widget, ttk.Entry)]
                    search = next(entry for entry in entries if int(entry.cget("width")) == 32)
                    tag_entry = next(entry for entry in entries if int(entry.cget("width")) == 36)
                    search_button = next(
                        widget for widget in widgets
                        if isinstance(widget, ttk.Button)
                        and widget.cget("text") == "Search"
                    )
                    search.insert(0, "seed")
                    search_button.event_generate("<ButtonPress-1>", x=10, y=10)
                    search_button.event_generate("<ButtonRelease-1>", x=10, y=10)
                    root.update()
                    self.assertEqual(len(tree.get_children()), 2)

                    def open_menu() -> None:
                        button.event_generate("<ButtonPress-1>", x=10, y=10)
                        button.event_generate("<ButtonRelease-1>", x=10, y=10)
                        root.update()
                        self.assertTrue(menu.winfo_ismapped())
                        self.assertEqual(
                            [menu.entrycget(index, "label") for index in range(3)],
                            ["Add tag to video", "Remove tag from video", "Edit video tags"],
                        )
                        menu.unpost()

                    tree.selection_set(*tree.get_children())
                    root.update()
                    tag_entry.insert(0, "extra")
                    open_menu()
                    menu.invoke(0)
                    self.assertEqual(
                        [ReelTag.get_video_tags(database_path, str(video)) for video in videos],
                        [["extra", "seed"], ["extra", "seed"]],
                    )

                    tree.selection_set(*tree.get_children())
                    root.update()
                    tag_entry.insert(0, "extra")
                    open_menu()
                    menu.invoke(1)
                    self.assertEqual(
                        [ReelTag.get_video_tags(database_path, str(video)) for video in videos],
                        [["seed"], ["seed"]],
                    )

                    tree.selection_set(*tree.get_children())
                    root.update()
                    with (
                        mock.patch.object(messagebox, "showinfo") as warning,
                        mock.patch.object(simpledialog, "askstring") as dialog,
                    ):
                        menu.invoke(2)
                    warning.assert_called_once()
                    dialog.assert_not_called()

                    tree.selection_set(tree.get_children()[0])
                    root.update()
                    with mock.patch.object(simpledialog, "askstring", return_value="seed, edited") as dialog:
                        open_menu()
                        menu.invoke(2)
                    self.assertEqual(dialog.call_args.kwargs["initialvalue"], "seed")
                    self.assertEqual(ReelTag.get_video_tags(database_path, str(videos[0])), ["edited", "seed"])
                    with mock.patch.object(simpledialog, "askstring", return_value=None):
                        menu.invoke(2)
                    self.assertEqual(ReelTag.get_video_tags(database_path, str(videos[0])), ["edited", "seed"])
                    tag_entry.insert(0, "current")
                    menu.invoke(0)
                    self.assertEqual(ReelTag.get_video_tags(database_path, str(videos[0])), ["current", "edited", "seed"])
                    tag_entry.insert(0, "current")
                    menu.invoke(1)
                    self.assertEqual(ReelTag.get_video_tags(database_path, str(videos[0])), ["edited", "seed"])
                    with mock.patch.object(simpledialog, "askstring", return_value=""):
                        menu.invoke(2)
                    self.assertEqual(ReelTag.get_video_tags(database_path, str(videos[0])), [])
                    self.assertEqual(errors, [])
                finally:
                    root.tk.call(root.protocol("WM_DELETE_WINDOW"))

            with (
                mock.patch.object(ReelTag, "DB_PATH", database_path),
                mock.patch.object(ReelTag, "DB_DIR", directory),
                mock.patch.object(ReelTag, "initialize_database", side_effect=lambda: initialize(database_path)),
                mock.patch.object(ReelTag, "LiveTagBridge", side_effect=OSError("test")),
                mock.patch.object(ReelTag, "generate_video_thumbnail", side_effect=RuntimeError("test")),
                mock.patch.object(ReelTag, "probe_video_duration", return_value=0.0),
                mock.patch.object(tk.Tk, "mainloop", exercise),
            ):
                ReelTag.main()
