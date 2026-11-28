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


class RelinkSelectedVideoTests(unittest.TestCase):
    def test_video_picker_filters_filenames_and_preserves_selection(self) -> None:
        tk = require_tk(self)
        from tkinter import ttk

        try:
            probe = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        probe.destroy()
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            db = directory / "tags.sqlite3"
            ReelTag.initialize_database(db)
            videos = [directory / "Alpha.MKV", directory / "beta.mp4"]
            for index, video in enumerate(videos):
                video.write_bytes(f"video-{index}".encode())
            initialize = ReelTag.initialize_database

            def descendants(widget):
                return [
                    child for item in widget.winfo_children()
                    for child in [item, *descendants(item)]
                ]

            def exercise(root):
                errors = []
                root.report_callback_exception = lambda *args: errors.append(args)

                def check_picker():
                    picker = next(
                        w for w in root.winfo_children()
                        if isinstance(w, tk.Toplevel)
                        and w.title() == "Choose videos to add to your library"
                    )
                    try:
                        widgets = descendants(picker)

                        def choose_from_browser(choose_file=False):
                            browser = next(
                                w for w in descendants(picker)
                                if isinstance(w, tk.Toplevel)
                                and w.title() == "Browse for videos"
                            )
                            browser_widgets = descendants(browser)
                            location = next(
                                w for w in browser_widgets
                                if isinstance(w, ttk.Entry)
                            )
                            location.delete(0, "end")
                            location.insert(0, str(directory))
                            next(
                                w for w in browser_widgets
                                if isinstance(w, ttk.Button) and w.cget("text") == "Go"
                            ).invoke()
                            browser_widgets = descendants(browser)
                            browser_files = next(
                                w for w in browser_widgets if isinstance(w, tk.Listbox)
                            )
                            self.assertEqual(
                                browser_files.get(0, "end"),
                                ("Alpha.MKV", "beta.mp4"),
                            )
                            if choose_file:
                                browser_files.selection_set(1)
                                next(
                                    w for w in browser_widgets
                                    if isinstance(w, ttk.Button)
                                    and w.cget("text") == "Choose this file"
                                ).invoke()
                            else:
                                next(
                                    w for w in browser_widgets
                                    if isinstance(w, ttk.Button)
                                    and w.cget("text") == "Choose this folder"
                                ).invoke()

                        browse = next(
                            w for w in widgets
                            if isinstance(w, tk.Canvas)
                            and getattr(w, "text", "") == "Browse…"
                        )
                        root.after(100, lambda: choose_from_browser(True))
                        browse.command()
                        widgets = descendants(picker)
                        tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
                        self.assertEqual(
                            [tree.item(i, "text") for i in tree.get_children()],
                            ["beta.mp4"],
                        )
                        folder_label = next(
                            w for w in widgets
                            if isinstance(w, ttk.Label) and w.cget("text") == "Folder"
                        )
                        next(
                            w for w in folder_label.master.winfo_children()
                            if isinstance(w, tk.Canvas) and getattr(w, "text", "") == "Go"
                        ).command()
                        self.assertEqual(len(tree.get_children()), 2)
                        search_label = next(
                            w for w in widgets
                            if isinstance(w, ttk.Label) and w.cget("text") == "File name"
                        )
                        search_entry = next(
                            w for w in search_label.master.winfo_children()
                            if isinstance(w, ttk.Entry)
                        )
                        search_entry.insert(0, "Alpha")
                        self.assertEqual(
                            [tree.item(i, "text") for i in tree.get_children()],
                            ["Alpha.MKV"],
                        )
                        next(
                            w for w in widgets
                            if isinstance(w, ttk.Button) and w.cget("textvariable")
                        ).invoke()
                        next(
                            w for w in widgets
                            if isinstance(w, ttk.Button)
                            and w.cget("text") == "Remove selected videos"
                        ).invoke()
                        self.assertEqual(tree.get_children(), ())
                        search_entry.delete(0, "end")
                        self.assertEqual(
                            [tree.item(i, "text") for i in tree.get_children()],
                            ["beta.mp4"],
                        )
                        next(
                            w for w in widgets
                            if isinstance(w, ttk.Button) and w.cget("text") == "Clear"
                        ).invoke()
                        self.assertEqual(tree.get_children(), ())

                        root.after(100, choose_from_browser)
                        browse.command()
                        widgets = descendants(picker)
                        tree = next(w for w in widgets if isinstance(w, ttk.Treeview))
                        select_all = next(
                            w for w in widgets
                            if isinstance(w, ttk.Button) and w.cget("textvariable")
                        )
                        selected = next(w for w in widgets if isinstance(w, tk.Listbox))

                        search_entry.insert(0, "aLpHa")
                        self.assertEqual(
                            [tree.item(i, "text") for i in tree.get_children()],
                            ["Alpha.MKV"],
                        )
                        select_all.invoke()
                        search_entry.delete(0, "end")
                        search_entry.insert(0, "BETA")
                        self.assertEqual(selected.get(0, "end"), ("Alpha.MKV",))
                        select_all.invoke()
                        search_entry.delete(0, "end")
                        search_entry.insert(0, "no match")
                        self.assertEqual(tree.get_children(), ())
                        select_all.invoke()
                        self.assertEqual(selected.get(0, "end"), ("Alpha.MKV", "beta.mp4"))
                        search_entry.delete(0, "end")
                        self.assertEqual(len(tree.get_children()), 2)
                        next(
                            w for w in widgets
                            if isinstance(w, tk.Canvas)
                            and getattr(w, "text", "") == "Choose selected"
                        ).command()
                    except Exception as error:
                        errors.append(error)
                        picker.destroy()

                try:
                    root.update()
                    add = next(
                        w for w in descendants(root)
                        if isinstance(w, tk.Canvas)
                        and getattr(w, "text", "") == "Add videos to library…"
                    )
                    root.after(100, check_picker)
                    add.command()
                    self.assertEqual(errors, [])
                    self.assertEqual(
                        {path for path, _tags in ReelTag.search_videos(db)},
                        {str(video) for video in videos},
                    )
                finally:
                    root.tk.call(root.protocol("WM_DELETE_WINDOW"))

            with (
                mock.patch.object(ReelTag, "DB_PATH", db),
                mock.patch.object(ReelTag, "DB_DIR", directory),
                mock.patch.object(ReelTag, "initialize_database", side_effect=lambda: initialize(db)),
                mock.patch.object(ReelTag, "LiveTagBridge", side_effect=OSError("test")),
                mock.patch.object(tk.Tk, "mainloop", exercise),
            ):
                ReelTag.main()

    def test_initial_window_sizes_and_proportional_scrollbars(self) -> None:
        tk = require_tk(self)
        from tkinter import ttk

        try:
            probe = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        probe.destroy()
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            db = directory / "tags.sqlite3"
            ReelTag.initialize_database(db)
            initialize = ReelTag.initialize_database

            def descendants(widget):
                return [
                    child for item in widget.winfo_children()
                    for child in [item, *descendants(item)]
                ]

            def assert_visible(window, widget):
                self.assertTrue(widget.winfo_ismapped(), str(widget))
                self.assertGreaterEqual(widget.winfo_rootx(), window.winfo_rootx())
                self.assertGreaterEqual(widget.winfo_rooty(), window.winfo_rooty())
                self.assertLessEqual(
                    widget.winfo_rootx() + widget.winfo_width(),
                    window.winfo_rootx() + window.winfo_width(),
                )
                self.assertLessEqual(
                    widget.winfo_rooty() + widget.winfo_height(),
                    window.winfo_rooty() + window.winfo_height(),
                )

            def thumb_pixels(scrollbar):
                x = scrollbar.winfo_width() // 2
                elements = [
                    scrollbar.identify(x, y)
                    for y in range(scrollbar.winfo_height())
                ]
                return elements.count("thumb"), sum(
                    element in ("thumb", "trough") for element in elements
                )

            def check_small_dialog(window, bottom_right_button):
                window.minsize(1, 1)
                window.geometry("300x200")
                window.update()
                viewport = next(
                    w for w in window.winfo_children() if isinstance(w, tk.Canvas)
                )
                viewport.xview_moveto(1)
                viewport.yview_moveto(1)
                window.update()
                self.assertAlmostEqual(viewport.xview()[1], 1)
                self.assertAlmostEqual(viewport.yview()[1], 1)
                assert_visible(viewport, bottom_right_button)

            def exercise(root):
                errors = []
                root.report_callback_exception = lambda *args: errors.append(args)

                def check_picker():
                    picker = next(
                        w for w in root.winfo_children()
                        if isinstance(w, tk.Toplevel) and w.title() == "Choose folders to scan"
                    )
                    try:
                        picker.update()
                        buttons = {
                            w.cget("text"): w for w in descendants(picker)
                            if isinstance(w, ttk.Button)
                        }
                        for button in buttons.values():
                            assert_visible(picker, button)

                        def check_browser():
                            browser = next(
                                w for w in picker.winfo_children()
                                if isinstance(w, tk.Toplevel) and w.title() == "Browse folders"
                            )
                            try:
                                browser.update()
                                for button in descendants(browser):
                                    if isinstance(button, ttk.Button):
                                        assert_visible(browser, button)
                                cancel = next(
                                    w for w in descendants(browser)
                                    if isinstance(w, ttk.Button) and w.cget("text") == "Cancel"
                                )
                                check_small_dialog(browser, cancel)
                            except Exception as error:
                                errors.append(error)
                            finally:
                                browser.destroy()

                        root.after(100, check_browser)
                        buttons["Add folder…"].invoke()
                        check_small_dialog(picker, buttons["Cancel"])
                    except Exception as error:
                        errors.append(error)
                    finally:
                        picker.destroy()

                def check_video_picker():
                    picker = next(
                        w for w in root.winfo_children()
                        if isinstance(w, tk.Toplevel)
                        and w.title() == "Choose videos to add to your library"
                    )
                    try:
                        picker.update()
                        for widget in descendants(picker):
                            if isinstance(widget, tk.Canvas) and hasattr(widget, "text"):
                                assert_visible(picker, widget)
                            if isinstance(widget, ttk.Button):
                                assert_visible(picker, widget)
                        cancel = next(
                            w for w in descendants(picker)
                            if isinstance(w, tk.Canvas) and getattr(w, "text", "") == "Cancel"
                        )
                        check_small_dialog(picker, cancel)
                        cancel.command()
                    except Exception as error:
                        errors.append(error)
                        picker.destroy()

                try:
                    root.update()
                    viewport = next(w for w in root.winfo_children() if isinstance(w, tk.Canvas))
                    page_bar = next(
                        w for w in root.winfo_children()
                        if isinstance(w, ttk.Scrollbar) and str(w.cget("orient")) == "vertical"
                    )
                    scan = next(
                        w for w in descendants(root)
                        if isinstance(w, tk.Canvas)
                        and getattr(w, "text", "") == "Scan for displaced videos…"
                    )
                    root.after(100, check_picker)
                    scan.command()
                    root.update()
                    self.assertEqual(errors, [])
                    page = next(w for w in viewport.winfo_children() if isinstance(w, ttk.Frame))
                    if page.winfo_reqheight() + 30 <= root.winfo_screenheight() - 80:
                        self.assertAlmostEqual(viewport.yview()[1], 1.0, places=2)
                        for widget in descendants(page):
                            if widget.winfo_ismapped() and (
                                isinstance(widget, ttk.Treeview)
                                or isinstance(widget, tk.Canvas) and hasattr(widget, "text")
                            ):
                                assert_visible(viewport, widget)
                    self.assertEqual(tuple(page_bar.get()), tuple(viewport.yview()))
                    root.geometry("600x400")
                    root.update()
                    self.assertEqual(tuple(page_bar.get()), tuple(viewport.yview()))
                    page_fraction = page_bar.get()[1] - page_bar.get()[0]
                    self.assertGreater(page_fraction, 0)
                    self.assertLess(page_fraction, 1)
                    thumb, track = thumb_pixels(page_bar)
                    self.assertGreater(thumb, 0)
                    self.assertAlmostEqual(thumb / track, page_fraction, delta=0.1)
                    root.geometry("600x500")
                    root.update()
                    self.assertGreater(page_bar.get()[1] - page_bar.get()[0], page_fraction)
                    self.assertEqual(tuple(page_bar.get()), tuple(viewport.yview()))
                    tree = next(w for w in descendants(root) if isinstance(w, ttk.Treeview))
                    tree_bar = next(
                        w for w in tree.master.winfo_children() if isinstance(w, ttk.Scrollbar)
                    )
                    for index in range(40):
                        tree.insert("", "end", values=(f"test-{index}", "", ""))
                    root.update()
                    self.assertEqual(tuple(tree_bar.get()), tuple(tree.yview()))
                    fraction = tree_bar.get()[1] - tree_bar.get()[0]
                    self.assertGreater(fraction, 0)
                    self.assertLess(fraction, 1)
                    thumb_before, track = thumb_pixels(tree_bar)
                    self.assertGreater(thumb_before, 0)
                    self.assertAlmostEqual(thumb_before / track, fraction, delta=0.1)
                    for index in range(40, 80):
                        tree.insert("", "end", values=(f"test-{index}", "", ""))
                    root.update()
                    self.assertLess(tree_bar.get()[1] - tree_bar.get()[0], fraction)
                    self.assertLess(thumb_pixels(tree_bar)[0], thumb_before)
                    self.assertEqual(tuple(tree_bar.get()), tuple(tree.yview()))
                    root.after(100, check_video_picker)
                    next(
                        w for w in descendants(root)
                        if isinstance(w, tk.Canvas)
                        and getattr(w, "text", "") == "Add videos to library…"
                    ).command()
                    self.assertEqual(errors, [])
                finally:
                    root.tk.call(root.protocol("WM_DELETE_WINDOW"))

            with (
                mock.patch.object(ReelTag, "DB_PATH", db),
                mock.patch.object(ReelTag, "DB_DIR", directory),
                mock.patch.object(ReelTag, "initialize_database", side_effect=lambda: initialize(db)),
                mock.patch.object(ReelTag, "LiveTagBridge", side_effect=OSError("test")),
                mock.patch.object(tk.Tk, "mainloop", exercise),
            ):
                ReelTag.main()

    def select_scan_folders(self, root, folder: Path) -> None:
        tk = require_tk(self)
        from tkinter import ttk

        picker = next(
            widget for widget in root.winfo_children()
            if isinstance(widget, tk.Toplevel)
            and widget.title() == "Choose folders to scan"
        )

        def descendants(widget):
            return [
                child for item in widget.winfo_children()
                for child in [item, *descendants(item)]
            ]

        buttons = {
            button.cget("text"): button
            for button in descendants(picker) if isinstance(button, ttk.Button)
        }
        def choose_current():
            dialog = next(
                w for w in descendants(picker)
                if isinstance(w, tk.Toplevel) and w.title() == "Browse folders"
            )
            widgets = descendants(dialog)
            entry = next(w for w in widgets if isinstance(w, ttk.Entry))
            entry.delete(0, "end")
            entry.insert(0, str(folder))
            next(w for w in widgets if isinstance(w, ttk.Button) and w.cget("text") == "Go").invoke()
            next(w for w in widgets if isinstance(w, ttk.Button) and w.cget("text") == "Add current folder").invoke()

        root.after(100, choose_current)
        buttons["Add folder…"].invoke()
        buttons["Scan folders"].invoke()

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
                connection.execute("INSERT INTO videos(path) VALUES (?)", (str(no_hash),))
                connection.execute(
                    "INSERT INTO video_tags(video_path, tag) VALUES (?, ?)",
                    (str(no_hash), "saved"),
                )
            unavailable = ReelTag.get_unavailable_videos(db)
            self.assertEqual(
                set(unavailable),
                {(str(missing), "favorite", "Missing"), (str(no_hash), "saved", "Missing; no hash")},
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
            result = ReelTag.relink_selected_videos(db, [str(duplicate)], threading.Event())
            self.assertEqual(result.skipped, 1)
            self.assertEqual(ReelTag.get_video_tags(db, str(original)), ["keep"])

            destination = root / "destination.mp4"
            destination.write_bytes(b"destination")
            ReelTag.add_video_tags(db, str(destination), ["different"])
            original.unlink()
            destination.write_bytes(b"original")
            result = ReelTag.relink_selected_videos(db, [str(destination)], threading.Event())
            self.assertEqual(result.skipped, 1)
            self.assertEqual(ReelTag.get_video_tags(db, str(original)), ["keep"])
            self.assertEqual(ReelTag.get_video_tags(db, str(destination)), ["different"])

    def test_missing_hash_and_file_errors_do_not_modify_library(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            db = root / "tags.sqlite3"
            ReelTag.initialize_database(db)
            missing = root / "missing.mp4"
            candidate = root / "candidate.mp4"
            candidate.write_bytes(b"video")
            with closing(ReelTag.connect_database(db)) as connection, connection:
                connection.execute("INSERT INTO videos(path) VALUES (?)", (str(missing),))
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
                db, [folders[0], nested, folders[1], folders[0]],
                threading.Event(), updates.append,
            )
            self.assertEqual(
                result.relinked,
                {str(old_paths[0]): str(new_paths[0]), str(old_paths[1]): str(new_paths[1])},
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
                db, [folder], threading.Event(), updates.append,
                [destinations[0], destinations[1], destinations[1], outside / "missing.mp4"],
            )
            self.assertEqual(len(result.relinked), 2)
            self.assertEqual(len(result.errors), 1)
            self.assertEqual(ReelTag.get_video_tags(db, str(destinations[1])), ["tag-1"])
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
                db, [root], threading.Event(), updates.append,
                [other, file_moved, explicit_mkv_moved]
            )
            self.assertEqual(result.relinked, {
                str(old): str(moved), str(mov_old): str(mov_moved),
                str(file_old): str(file_moved),
                str(mkv_old): str(mkv_moved),
                str(explicit_mkv_old): str(explicit_mkv_moved),
            })
            self.assertEqual(len(result.errors), 1)
            self.assertIn("Only MP4, MOV, and MKV files", result.errors[0])
            self.assertEqual(ReelTag.get_video_tags(db, str(mov_moved)), ["mov"])
            self.assertEqual(ReelTag.get_video_tags(db, str(file_moved)), ["explicit"])
            self.assertEqual(ReelTag.get_video_tags(db, str(mkv_moved)), ["mkv"])
            self.assertEqual(ReelTag.get_video_tags(db, str(explicit_mkv_moved)), ["explicit mkv"])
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
                folder / "one.mp4", nested / "two.mov", root / "three.MOV",
                nested / "four.mkv", root / "five.MKV",
            ]
            for index, video in enumerate(videos):
                video.write_bytes(f"new video {index}".encode())
            (folder / "ignored.avi").write_bytes(b"ignored")
            duplicate = folder / "duplicate.mp4"
            duplicate.write_bytes(videos[2].read_bytes())

            result = ReelTag.scan_folders_for_displaced_videos(
                db, [folder, nested], threading.Event(),
                files=[videos[2], videos[2], videos[4]]
            )

            self.assertEqual(set(result.added), {str(video) for video in videos})
            self.assertEqual(result.skipped, 1)
            self.assertEqual(result.errors, [])
            with closing(ReelTag.connect_database(db)) as connection:
                rows = dict(connection.execute("SELECT path, file_hash FROM videos"))
            self.assertEqual(
                rows, {str(video): ReelTag.hash_video_file(str(video)) for video in videos}
            )
            again = ReelTag.scan_folders_for_displaced_videos(
                db, [folder], threading.Event(), files=[videos[2], videos[4]]
            )
            self.assertEqual(again.added, [])
            self.assertEqual(again.skipped, 1)
            self.assertEqual(ReelTag.get_library_video_count(db), 5)
            another = folder / "another.MP4"
            another.write_bytes(b"another video")
            later = ReelTag.scan_folder_for_displaced_videos(db, folder, threading.Event())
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

            with mock.patch.object(ReelTag, "hash_video_file", side_effect=OSError("read failed")):
                failed = ReelTag.scan_folder_for_displaced_videos(db, root, threading.Event())
            self.assertEqual(failed.added, [])
            self.assertIn("read failed", failed.errors[0])

            with closing(ReelTag.connect_database(db)) as connection, connection:
                connection.execute(
                    "CREATE TRIGGER reject_insert BEFORE INSERT ON videos "
                    "BEGIN SELECT RAISE(ABORT, 'insert rejected'); END"
                )
            failed = ReelTag.scan_folder_for_displaced_videos(db, root, threading.Event())
            self.assertEqual(failed.added, [])
            self.assertIn("insert rejected", failed.errors[0])
            self.assertEqual(ReelTag.get_library_video_count(db), 0)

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

            with mock.patch.object(ReelTag, "hash_video_file", side_effect=change_during_hash):
                result = ReelTag.scan_folder_for_displaced_videos(db, root, threading.Event())
            self.assertEqual(result.added, [])
            self.assertIn("changed while", result.errors[0])

            stop = threading.Event()

            def cancel_during_hash(path: str) -> str:
                digest = original_hash(path)
                stop.set()
                return digest

            with mock.patch.object(ReelTag, "hash_video_file", side_effect=cancel_during_hash):
                result = ReelTag.scan_folder_for_displaced_videos(db, root, stop)
            self.assertEqual(result.added, [])
            self.assertEqual(result.errors, [])
            self.assertEqual(ReelTag.get_library_video_count(db), 0)

    def test_multi_folder_dialog_add_remove_and_scan(self) -> None:
        tk = require_tk(self)
        from tkinter import filedialog, messagebox, ttk

        try:
            probe = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        probe.destroy()
        with tempfile.TemporaryDirectory() as temporary_directory:
            root_dir = Path(temporary_directory)
            db = root_dir / "tags.sqlite3"
            ReelTag.initialize_database(db)
            folders = [root_dir / name for name in ("cats", "dogs", "birds")]
            old_paths = []
            new_paths = []
            for index, folder in enumerate(folders):
                folder.mkdir()
                old = root_dir / f"old-{index}.mp4"
                old.write_bytes(f"video-{index}".encode())
                ReelTag.add_video_tags(db, str(old), [f"tag-{index}"])
                moved = folder / ("video.MKV" if index == 2 else "video.mp4")
                old.rename(moved)
                old_paths.append(old)
                new_paths.append(moved)
            initialize = ReelTag.initialize_database

            def descendants(widget):
                return [
                    child for item in widget.winfo_children()
                    for child in [item, *descendants(item)]
                ]

            def exercise(root: tk.Tk) -> None:
                errors = []
                root.report_callback_exception = lambda *args: errors.append(args)

                def choose_folders():
                    picker = next(
                        w for w in root.winfo_children()
                        if isinstance(w, tk.Toplevel)
                        and w.title() == "Choose folders to scan"
                    )
                    try:
                        widgets = descendants(picker)
                        buttons = {
                            w.cget("text"): w for w in widgets
                            if isinstance(w, ttk.Button)
                        }
                        def choose_multiple():
                            browser = next(
                                w for w in descendants(picker)
                                if isinstance(w, tk.Toplevel) and w.title() == "Browse folders"
                            )
                            browser_widgets = descendants(browser)
                            entry = next(w for w in browser_widgets if isinstance(w, ttk.Entry))
                            entry.delete(0, "end")
                            entry.insert(0, str(root_dir))
                            next(w for w in browser_widgets if isinstance(w, ttk.Button) and w.cget("text") == "Go").invoke()
                            choices = next(w for w in browser_widgets if isinstance(w, tk.Listbox))
                            names = choices.get(0, "end")
                            choices.selection_set(names.index("cats"))
                            choices.selection_set(names.index("dogs"))
                            next(w for w in browser_widgets if isinstance(w, ttk.Button) and w.cget("text") == "Add selected folders").invoke()

                        root.after(100, choose_multiple)
                        buttons["Add folder…"].invoke()
                        buttons["Browse files…"].invoke()
                        folder_list = next(w for w in widgets if isinstance(w, tk.Listbox))
                        self.assertEqual(folder_list.size(), 3)
                        folder_list.selection_set(1)
                        buttons["Remove selected"].invoke()
                        self.assertEqual(folder_list.size(), 2)
                        buttons["Scan folders"].invoke()
                    except Exception as error:
                        errors.append(error)
                        picker.destroy()

                try:
                    root.update()
                    scan = next(
                        w for w in descendants(root)
                        if isinstance(w, tk.Canvas)
                        and getattr(w, "text", "") == "Scan for displaced videos…"
                    )
                    root.after(100, choose_folders)
                    scan.command()
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline and not info.called and not errors:
                        root.update()
                        time.sleep(0.02)
                    self.assertEqual(errors, [])
                    info.assert_called_once()
                    self.assertIn("2 relinked", info.call_args.args[1])
                    self.assertEqual(ReelTag.get_video_tags(db, str(new_paths[0])), ["tag-0"])
                    self.assertEqual(ReelTag.get_video_tags(db, str(new_paths[2])), ["tag-2"])
                    self.assertEqual(ReelTag.get_video_tags(db, str(old_paths[1])), ["tag-1"])
                    tree = next(w for w in descendants(root) if isinstance(w, ttk.Treeview))
                    rows = tree.get_children()
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(tree.item(rows[0], "values")[0], str(old_paths[1]))
                finally:
                    root.tk.call(root.protocol("WM_DELETE_WINDOW"))

            with (
                mock.patch.object(ReelTag, "DB_PATH", db),
                mock.patch.object(ReelTag, "DB_DIR", root_dir),
                mock.patch.object(ReelTag, "initialize_database", side_effect=lambda: initialize(db)),
                mock.patch.object(ReelTag, "LiveTagBridge", side_effect=OSError("test")),
                mock.patch.object(
                    filedialog, "askopenfilenames", return_value=(str(new_paths[2]),)
                ) as browse_files,
                mock.patch.object(messagebox, "showinfo") as info,
                mock.patch.object(tk.Tk, "mainloop", exercise),
            ):
                ReelTag.main()
                self.assertEqual(
                    browse_files.call_args.kwargs["filetypes"],
                    [("MP4, MOV, and MKV video files",
                      "*.[mM][pP]4 *.[mM][oO][vV] *.[mM][kK][vV]")],
                )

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
                ReelTag.scan_folder_for_displaced_videos(db, root / "absent", threading.Event())
            error = PermissionError(13, "Permission denied", str(root / "private"))
            def failing_walk(folder, onerror):
                onerror(error)
                return iter(())
            with mock.patch.object(ReelTag.os, "walk", side_effect=failing_walk):
                result = ReelTag.scan_folder_for_displaced_videos(db, root, threading.Event())
            self.assertEqual(len(result.errors), 1)
            self.assertIn("Permission denied", result.errors[0])

    def test_scan_button_relinks_selected_folder(self) -> None:
        tk = require_tk(self)
        from tkinter import filedialog, messagebox, ttk

        try:
            probe = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        probe.destroy()
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            db = directory / "tags.sqlite3"
            ReelTag.initialize_database(db)
            old = directory / "old.mp4"
            old.write_bytes(b"video")
            ReelTag.add_video_tags(db, str(old), ["favorite"])
            moved = directory / "moved.mp4"
            old.rename(moved)
            still_missing = directory / "still-missing.mp4"
            still_missing.write_bytes(b"other video")
            ReelTag.add_video_tags(db, str(still_missing), ["other"])
            still_missing.unlink()
            initialize = ReelTag.initialize_database
            hash_started = threading.Event()
            release_hash = threading.Event()
            original_hash = ReelTag.hash_video_file

            def slow_hash(path: str) -> str:
                hash_started.set()
                if not release_hash.wait(10):
                    raise RuntimeError("Test timed out waiting to resume scan")
                return original_hash(path)

            def descendants(widget: tk.Misc) -> list[tk.Misc]:
                return [
                    child for item in widget.winfo_children()
                    for child in [item, *descendants(item)]
                ]

            def exercise(root: tk.Tk) -> None:
                errors = []
                root.report_callback_exception = lambda *args: errors.append(args)

                try:
                    root.geometry("600x400")
                    root.update()
                    widgets = descendants(root)
                    labels = {
                        getattr(w, "text", "") for w in widgets
                        if isinstance(w, tk.Canvas)
                    }
                    self.assertNotIn("Show missing videos", labels)
                    self.assertNotIn("Remove selected from library…", labels)
                    viewport = next(
                        w for w in root.winfo_children()
                        if isinstance(w, tk.Canvas)
                    )
                    self.assertLess(viewport.yview()[1], 1.0)
                    viewport.yview_moveto(1)
                    root.update()
                    self.assertGreater(viewport.yview()[0], 0)
                    tree = next(w for w in descendants(root) if isinstance(w, ttk.Treeview))
                    scan = next(
                        w for w in descendants(root)
                        if isinstance(w, tk.Canvas) and getattr(w, "text", "") == "Scan for displaced videos…"
                    )
                    root.after(100, lambda: self.select_scan_folders(root, directory))
                    scan.command()
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline and not hash_started.is_set():
                        root.update()
                        time.sleep(0.02)
                    self.assertTrue(hash_started.is_set())
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        root.update()
                        progress = [
                            w for w in descendants(root)
                            if isinstance(w, ttk.Progressbar)
                        ]
                        if progress and str(progress[0].cget("mode")) == "determinate":
                            break
                        time.sleep(0.02)
                    self.assertEqual(str(progress[0].cget("mode")), "determinate")
                    self.assertEqual(float(progress[0].cget("maximum")), 1)
                    self.assertEqual(float(progress[0].cget("value")), 0)
                    progress_window = progress[0].winfo_toplevel()
                    progress_label = next(
                        w for w in descendants(progress_window)
                        if isinstance(w, tk.Label)
                    )
                    root.setvar(progress_label.cget("textvariable"), "Checking videos\n" + "long-path/" * 100)
                    root.update()
                    cancel = next(
                        w for w in descendants(progress_window)
                        if isinstance(w, ttk.Button) and w.cget("text") == "Cancel scan"
                    )
                    self.assertLessEqual(
                        cancel.winfo_rooty() + cancel.winfo_height(),
                        progress_window.winfo_rooty() + progress_window.winfo_height(),
                    )
                    release_hash.set()
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline and not info.called and not errors:
                        root.update()
                        time.sleep(0.02)
                    self.assertEqual(errors, [])
                    info.assert_called_once()
                    self.assertIn("1 relinked", info.call_args.args[1])
                    self.assertEqual(ReelTag.get_video_tags(db, str(moved)), ["favorite"])
                    rows = tree.get_children()
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(
                        tuple(tree.item(rows[0], "values")),
                        (str(still_missing), "other", "Missing"),
                    )
                    for index in range(30):
                        tree.insert("", "end", values=(f"test-{index}", "", ""))
                    root.update()
                    page_scrollbar = next(
                        w for w in root.winfo_children()
                        if isinstance(w, ttk.Scrollbar) and str(w.cget("orient")) == "vertical"
                    )
                    library_scrollbar = next(
                        w for w in tree.master.winfo_children()
                        if isinstance(w, ttk.Scrollbar) and str(w.cget("orient")) == "vertical"
                    )
                    self.assertTrue(page_scrollbar.winfo_ismapped())
                    viewport.yview_moveto(1)
                    viewport.xview_moveto(1)
                    root.update()
                    self.assertTrue(
                        library_scrollbar.winfo_ismapped(),
                        f"tree={tree.winfo_geometry()} frame={tree.master.winfo_geometry()} "
                        f"scrollbar={library_scrollbar.winfo_geometry()} "
                        f"page={viewport.yview()}",
                    )

                    def move_scrollbar(scrollbar: ttk.Scrollbar, position: str) -> None:
                        command = root.tk.splitlist(scrollbar.cget("command"))
                        root.tk.call(*command, "moveto", position)
                        root.update()

                    move_scrollbar(page_scrollbar, "0")
                    self.assertAlmostEqual(viewport.yview()[0], 0)
                    header = next(
                        w for w in descendants(root)
                        if isinstance(w, ttk.Label) and w.cget("text") == "Reeltag"
                    )
                    self.assertGreaterEqual(header.winfo_rooty(), viewport.winfo_rooty())
                    page_position = viewport.yview()
                    move_scrollbar(library_scrollbar, "1")
                    self.assertAlmostEqual(tree.yview()[1], 1)
                    self.assertEqual(viewport.yview(), page_position)
                    library_position = tree.yview()
                    move_scrollbar(page_scrollbar, "1")
                    self.assertAlmostEqual(viewport.yview()[1], 1)
                    status_bar = tree.master.master.master.winfo_children()[-1]
                    self.assertLessEqual(
                        status_bar.winfo_rooty() + status_bar.winfo_height(),
                        viewport.winfo_rooty() + viewport.winfo_height(),
                    )
                    self.assertEqual(tree.yview(), library_position)
                    move_scrollbar(library_scrollbar, "0")
                    self.assertAlmostEqual(tree.yview()[0], 0)
                finally:
                    release_hash.set()
                    root.tk.call(root.protocol("WM_DELETE_WINDOW"))

            with (
                mock.patch.object(ReelTag, "DB_PATH", db),
                mock.patch.object(ReelTag, "DB_DIR", directory),
                mock.patch.object(ReelTag, "initialize_database", side_effect=lambda: initialize(db)),
                mock.patch.object(ReelTag, "LiveTagBridge", side_effect=OSError("test")),
                mock.patch.object(ReelTag, "generate_video_thumbnail", side_effect=RuntimeError("test")),
                mock.patch.object(ReelTag, "hash_video_file", side_effect=slow_hash),
                mock.patch.object(messagebox, "showinfo") as info,
                mock.patch.object(tk.Tk, "mainloop", exercise),
            ):
                ReelTag.main()

    def test_cancel_scan_keeps_missing_video_and_stops_progress(self) -> None:
        tk = require_tk(self)
        from tkinter import filedialog, messagebox, ttk

        try:
            probe = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        probe.destroy()
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            db = directory / "tags.sqlite3"
            ReelTag.initialize_database(db)
            old = directory / "old.mp4"
            old.write_bytes(b"video")
            ReelTag.add_video_tags(db, str(old), ["favorite"])
            moved = directory / "moved.mp4"
            old.rename(moved)
            initialize = ReelTag.initialize_database
            original_hash = ReelTag.hash_video_file
            started = threading.Event()
            release = threading.Event()

            def slow_hash(path: str) -> str:
                started.set()
                if not release.wait(10):
                    raise RuntimeError("Test timed out waiting to resume scan")
                return original_hash(path)

            def descendants(widget: tk.Misc) -> list[tk.Misc]:
                return [
                    child for item in widget.winfo_children()
                    for child in [item, *descendants(item)]
                ]

            def exercise(root: tk.Tk) -> None:
                errors = []
                root.report_callback_exception = lambda *args: errors.append(args)
                try:
                    root.update()
                    scan = next(
                        w for w in descendants(root)
                        if isinstance(w, tk.Canvas)
                        and getattr(w, "text", "") == "Scan for displaced videos…"
                    )
                    root.after(100, lambda: self.select_scan_folders(root, directory))
                    scan.command()
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline and not started.is_set():
                        root.update()
                        time.sleep(0.02)
                    self.assertTrue(started.is_set())
                    cancel = next(
                        w for w in descendants(root)
                        if isinstance(w, ttk.Button) and w.cget("text") == "Cancel scan"
                    )
                    cancel.invoke()
                    self.assertIn("disabled", cancel.state())
                    release.set()
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline and not info.called and not errors:
                        root.update()
                        time.sleep(0.02)
                    self.assertEqual(errors, [])
                    info.assert_called_once()
                    self.assertEqual(info.call_args.args[0], "Scan cancelled")
                    self.assertEqual(ReelTag.get_video_tags(db, str(old)), ["favorite"])
                    tree = next(w for w in descendants(root) if isinstance(w, ttk.Treeview))
                    self.assertEqual(tree.item(tree.get_children()[0], "values")[0], str(old))
                    self.assertFalse(any(isinstance(w, ttk.Progressbar) for w in descendants(root)))
                finally:
                    release.set()
                    root.tk.call(root.protocol("WM_DELETE_WINDOW"))

            with (
                mock.patch.object(ReelTag, "DB_PATH", db),
                mock.patch.object(ReelTag, "DB_DIR", directory),
                mock.patch.object(ReelTag, "initialize_database", side_effect=lambda: initialize(db)),
                mock.patch.object(ReelTag, "LiveTagBridge", side_effect=OSError("test")),
                mock.patch.object(ReelTag, "hash_video_file", side_effect=slow_hash),
                mock.patch.object(messagebox, "showinfo") as info,
                mock.patch.object(tk.Tk, "mainloop", exercise),
            ):
                ReelTag.main()
