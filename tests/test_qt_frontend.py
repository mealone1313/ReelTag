import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock


class QtFrontendSmokeTests(unittest.TestCase):
    def test_linux_installer_creates_qt_desktop_launcher(self) -> None:
        try:
            from PySide6 import QtCore  # noqa: F401
        except ImportError as error:
            self.skipTest(f"PySide6 unavailable: {error}")

        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as home:
            environment = os.environ.copy()
            environment["HOME"] = home
            environment["PYTHONPATH"] = os.pathsep.join(
                path for path in sys.path if path
            )
            data_home = Path(home) / "xdg-data"
            environment["XDG_DATA_HOME"] = str(data_home)
            Path(home, "Desktop").mkdir()
            old_desktop = data_home / "applications"
            old_desktop.mkdir(parents=True)
            (old_desktop / "reeltag.desktop").write_text(
                "[Desktop Entry]\nName=Old Reeltag\n", encoding="utf-8"
            )
            (old_desktop / "reeltag-qt.desktop").write_text(
                "[Desktop Entry]\nName=Old Reeltag Qt\n", encoding="utf-8"
            )
            old_icon = data_home / "icons/hicolor/256x256/apps/reeltag.png"
            old_icon.parent.mkdir(parents=True)
            old_icon.touch()
            old_vlc_extension = data_home / "vlc/lua/extensions/reeltag.lua"
            old_vlc_extension.parent.mkdir(parents=True)
            old_vlc_extension.touch()
            old_app_dir = Path(home) / ".local" / "opt" / "reeltag"
            old_app_dir.mkdir(parents=True)
            (old_app_dir / "reeltag.py").write_text(
                "# old Tkinter entry point\n", encoding="utf-8"
            )
            (old_app_dir / "launch-reeltag-qt.sh").write_text(
                "# old Qt launcher\n", encoding="utf-8"
            )
            (Path(home) / "Desktop" / "Reeltag Qt.desktop").write_text(
                "[Desktop Entry]\nName=Old Reeltag Qt\n", encoding="utf-8"
            )
            (Path(home, "Desktop") / "Reeltag.desktop").write_text(
                "[Desktop Entry]\nName=Old Reeltag\n", encoding="utf-8"
            )
            result = subprocess.run(
                [str(project / "install-video-tags.sh")],
                cwd=project,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            desktop_file = data_home / "applications" / "reeltag.desktop"
            installed_app = Path(home) / ".local" / "opt" / "reeltag" / "ReelTagQt.py"
            installed_core = (
                Path(home) / ".local" / "opt" / "reeltag" / "reeltag_core.py"
            )
            installed_launcher = (
                Path(home) / ".local" / "opt" / "reeltag" / "launch-reeltag.sh"
            )
            installed_uninstaller = (
                Path(home) / ".local" / "opt" / "reeltag" / "uninstall-video-tags.sh"
            )
            python_executable = (
                Path(home) / ".local" / "opt" / "reeltag" / "python-executable"
            )
            python_path = Path(home) / ".local" / "opt" / "reeltag" / "python-path"
            contents = desktop_file.read_text(encoding="utf-8")
            self.assertIn(f"Exec={installed_launcher}", contents)
            self.assertIn("Name=ReelTag", contents)
            installed_icon = (
                data_home / "icons" / "hicolor" / "256x256" / "apps" / "ReelTag.png"
            )
            self.assertIn(f"Icon={installed_icon}", contents)
            self.assertEqual(
                installed_icon.read_bytes(),
                (project / "assets" / "ReelTag.png").read_bytes(),
            )
            self.assertTrue((data_home / "vlc/lua/extensions/ReelTag.lua").is_file())
            self.assertFalse(old_icon.exists())
            self.assertFalse(old_vlc_extension.exists())
            self.assertTrue(installed_app.is_file())
            self.assertTrue(installed_core.is_file())
            self.assertTrue(installed_launcher.is_file())
            self.assertTrue(installed_uninstaller.is_file())
            self.assertEqual(
                Path(python_executable.read_text(encoding="utf-8").strip()).resolve(),
                Path(sys.executable).resolve(),
            )
            self.assertTrue(python_path.read_text(encoding="utf-8").strip())
            self.assertEqual(
                (old_app_dir / "assets" / "ReelTag.png").read_bytes(),
                (project / "assets" / "ReelTag.png").read_bytes(),
            )
            self.assertTrue(Path(home, "Desktop", "ReelTag.desktop").is_file())
            self.assertFalse((data_home / "applications" / "ReelTag.desktop").exists())
            self.assertFalse(
                (data_home / "applications" / "reeltag-qt.desktop").exists()
            )
            self.assertFalse((old_app_dir / "reeltag.py").exists())
            self.assertFalse((old_app_dir / "launch-reeltag-qt.sh").exists())
            self.assertFalse((Path(home) / "Desktop" / "Reeltag Qt.desktop").exists())
            self.assertFalse((Path(home, "Desktop") / "Reeltag.desktop").exists())

    def test_linux_uninstaller_removes_only_owned_files_and_preserves_data(
        self,
    ) -> None:
        try:
            from PySide6 import QtCore  # noqa: F401
        except ImportError as error:
            self.skipTest(f"PySide6 unavailable: {error}")

        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as home:
            environment = os.environ.copy()
            environment["HOME"] = home
            environment["PYTHONPATH"] = os.pathsep.join(
                path for path in sys.path if path
            )
            data_home = Path(home) / "xdg-data"
            environment["XDG_DATA_HOME"] = str(data_home)
            desktop = Path(home) / "Desktop"
            desktop.mkdir()

            install = subprocess.run(
                [str(project / "install-video-tags.sh")],
                cwd=project,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(install.returncode, 0, install.stderr)

            app_dir = Path(home) / ".local" / "opt" / "reeltag"
            library_dir = data_home / "reeltag"
            library_dir.mkdir(parents=True, exist_ok=True)
            database = library_dir / ".video-tags.sqlite3"
            database.write_bytes(b"preserve database")
            backup = library_dir / "backups" / "before-update.sqlite3"
            backup.parent.mkdir()
            backup.write_bytes(b"preserve backup")
            preferences = library_dir / ".reeltag-theme.json"
            preferences.write_text('{"dark_mode": true}\n', encoding="utf-8")
            unrelated_app_file = app_dir / "keep.txt"
            unrelated_app_file.write_text("unrelated", encoding="utf-8")
            unrelated_desktop = data_home / "applications" / "Other.desktop"
            unrelated_desktop.write_text("unrelated", encoding="utf-8")
            unrelated_shortcut = desktop / "Other.desktop"
            unrelated_shortcut.write_text("unrelated", encoding="utf-8")
            native_extension_dir = data_home / "vlc" / "lua" / "extensions"
            native_extension_dir.mkdir(parents=True, exist_ok=True)
            unrelated_extension = native_extension_dir / "Other.lua"
            unrelated_extension.write_text("-- unrelated\n", encoding="utf-8")
            flatpak_extension = (
                Path(home)
                / ".var/app/org.videolan.VLC/data/vlc/lua/extensions/ReelTag.lua"
            )
            flatpak_extension.parent.mkdir(parents=True, exist_ok=True)
            flatpak_extension.write_text("-- reel tag\n", encoding="utf-8")

            database_hash = database.read_bytes()
            uninstall = subprocess.run(
                [str(project / "uninstall-video-tags.sh")],
                cwd=project,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
            self.assertIn(str(library_dir), uninstall.stdout)
            self.assertIn("Preserved portable", uninstall.stdout)
            self.assertEqual(database.read_bytes(), database_hash)
            self.assertEqual(backup.read_bytes(), b"preserve backup")
            self.assertTrue(preferences.is_file())
            self.assertTrue(unrelated_app_file.is_file())
            self.assertTrue(unrelated_desktop.is_file())
            self.assertTrue(unrelated_shortcut.is_file())
            self.assertTrue(unrelated_extension.is_file())
            self.assertFalse((app_dir / "ReelTagQt.py").exists())
            self.assertFalse((app_dir / "reeltag_core.py").exists())
            self.assertFalse((app_dir / "uninstall-video-tags.sh").exists())
            self.assertFalse((data_home / "applications/reeltag.desktop").exists())
            self.assertFalse((desktop / "ReelTag.desktop").exists())
            self.assertFalse(
                (data_home / "icons/hicolor/256x256/apps/ReelTag.png").exists()
            )
            self.assertFalse((native_extension_dir / "ReelTag.lua").exists())
            self.assertFalse(flatpak_extension.exists())

            repeat = subprocess.run(
                [str(project / "uninstall-video-tags.sh")],
                cwd=project,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(repeat.returncode, 0, repeat.stderr)
            self.assertEqual(database.read_bytes(), database_hash)
            self.assertTrue(unrelated_app_file.is_file())

    def test_linux_uninstaller_does_not_follow_symlinked_app_directory(self) -> None:
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as home:
            environment = os.environ.copy()
            environment["HOME"] = home
            environment["XDG_DATA_HOME"] = str(Path(home) / "xdg-data")
            outside = Path(home) / "outside"
            outside.mkdir()
            sentinel = outside / "ReelTagQt.py"
            sentinel.write_text("preserve", encoding="utf-8")
            app_dir = Path(home) / ".local" / "opt" / "reeltag"
            app_dir.parent.mkdir(parents=True)
            app_dir.symlink_to(outside, target_is_directory=True)

            result = subprocess.run(
                [str(project / "uninstall-video-tags.sh")],
                cwd=project,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(app_dir.is_symlink())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve")
            self.assertIn("because it is a symlink", result.stdout)

    def test_linux_uninstaller_does_not_follow_symlinked_app_parent(self) -> None:
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as home:
            environment = os.environ.copy()
            environment["HOME"] = home
            environment["XDG_DATA_HOME"] = str(Path(home) / "xdg-data")
            outside = Path(home) / "outside"
            installed = outside / "opt" / "reeltag"
            installed.mkdir(parents=True)
            sentinel = installed / "ReelTagQt.py"
            sentinel.write_text("preserve", encoding="utf-8")
            dot_local = Path(home) / ".local"
            dot_local.symlink_to(outside, target_is_directory=True)

            result = subprocess.run(
                [str(project / "uninstall-video-tags.sh")],
                cwd=project,
                env=environment,
                capture_output=True,
                text=True,
                timeout=30,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(dot_local.is_symlink())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve")
            self.assertIn("symlinked directory", result.stdout)

    def test_qt_launcher_uses_recorded_python_and_replaces_stale_log(self) -> None:
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as home:
            app_dir = Path(home) / ".local" / "opt" / "reeltag"
            app_dir.mkdir(parents=True)
            launcher = app_dir / "launch-reeltag.sh"
            launcher.write_bytes((project / "launch-reeltag.sh").read_bytes())
            launcher.chmod(0o755)
            fake_python = Path(home) / "fake-python"
            fake_python.write_text(
                "#!/bin/sh\n"
                'printf "latest startup failure\\n" >&2\n'
                'printf "python path: %s\\n" "$PYTHONPATH" >&2\n'
                "exit 1\n",
                encoding="utf-8",
            )
            fake_python.chmod(0o755)
            (app_dir / "python-executable").write_text(
                f"{fake_python}\n", encoding="utf-8"
            )
            (app_dir / "python-path").write_text(
                "/custom/python/site-packages\n", encoding="utf-8"
            )
            (app_dir / "ReelTagQt.py").write_text("", encoding="utf-8")
            log_file = Path(home) / "reeltag-launch.log"
            log_file.write_text("PySide6 is required\n", encoding="utf-8")
            environment = os.environ.copy()
            environment["HOME"] = home

            result = subprocess.run(
                [str(launcher)],
                cwd=project,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=5,
            )

            self.assertEqual(result.returncode, 1)
            self.assertEqual(
                log_file.read_text(encoding="utf-8"),
                "latest startup failure\npython path: /custom/python/site-packages\n",
            )

    def test_qt_frontend_starts_without_tkinter_ui(self) -> None:
        try:
            from PySide6 import QtCore  # noqa: F401
        except ImportError as error:
            self.skipTest(f"PySide6 unavailable: {error}")

        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary_directory:
            environment = os.environ.copy()
            environment["QT_QPA_PLATFORM"] = "offscreen"
            environment["XDG_DATA_HOME"] = str(Path(temporary_directory) / "data")
            environment["XDG_STATE_HOME"] = str(Path(temporary_directory) / "state")
            process = subprocess.Popen(
                [sys.executable, str(project / "ReelTagQt.py")],
                cwd=project,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline and process.poll() is None:
                    time.sleep(0.05)
                if process.poll() is not None:
                    _, error_output = process.communicate()
                    self.fail("Qt frontend exited during startup: " + error_output)
            finally:
                process.terminate()
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()

            database = (
                Path(temporary_directory) / "data" / "reeltag" / ".video-tags.sqlite3"
            )
            self.assertTrue(database.is_file())

    def test_z_database_startup_error_is_shown_after_qapplication_exists(self) -> None:
        try:
            from PySide6 import QtWidgets  # noqa: F401
        except ImportError as error:
            self.skipTest(f"PySide6 unavailable: {error}")

        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary_directory:
            db_path = Path(temporary_directory) / ".video-tags.sqlite3"
            db_path.write_bytes(b"corrupt database")
            script = """
import os
from pathlib import Path
from unittest import mock
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6 import QtWidgets
import reeltag_core as ReelTag
import ReelTagQt
db_path = Path(os.environ["REELTAG_TEST_DB"])
states = []
details = []
def close_dialog(dialog):
    states.append(QtWidgets.QApplication.instance() is not None)
    label = "Open data folder" if len(states) == 1 else "Close"
    button = next(
        button for button in dialog.buttons()
        if button.text().replace("&", "") == label
    )
    button.click()
    return 0
with (
    mock.patch.object(ReelTag, "DB_PATH", db_path),
    mock.patch.object(ReelTag, "DB_DIR", db_path.parent),
    mock.patch.object(QtWidgets.QMessageBox, "exec", close_dialog),
    mock.patch.object(
        QtWidgets.QMessageBox, "setDetailedText",
        lambda dialog, text: details.append(text),
    ),
    mock.patch.object(Path, "mkdir", side_effect=PermissionError("denied folder")),
):
    try:
        ReelTagQt.main()
    except SystemExit as error:
        assert error.code == 1
assert states == [True, True]
assert details[-1] == "denied folder", details
"""
            environment = os.environ.copy()
            environment["REELTAG_TEST_DB"] = str(db_path)
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=project,
                env=environment,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_custom_chooser_filters_and_extended_selection(self) -> None:
        try:
            from PySide6 import QtCore, QtTest, QtWidgets

            import reeltag_core as ReelTag
            import ReelTagQt
        except ImportError as error:
            self.skipTest(f"PySide6 unavailable: {error}")

        with tempfile.TemporaryDirectory() as temporary_directory:
            db_path = Path(temporary_directory) / ".video-tags.sqlite3"
            chooser_path = Path(temporary_directory) / "chooser"
            chooser_path.mkdir()
            for name in ("a.mp4", "b.MOV", "c.mkv", "ignore.txt"):
                (chooser_path / name).write_bytes(name.encode())
            executable = chooser_path / "player.bin"
            executable.write_bytes(b"player")
            executable.chmod(0o755)
            (chooser_path / "backup.sqlite3").write_bytes(b"backup")

            def run_test(application: QtWidgets.QApplication) -> int:
                self.assertNotIn(
                    "QFileDialog",
                    Path(ReelTagQt.__file__).read_text(encoding="utf-8"),
                )
                window = next(
                    widget
                    for widget in application.topLevelWidgets()
                    if widget.windowTitle() == "ReelTag"
                )
                chooser_type = window.chooser_type

                def settle() -> None:
                    for _ in range(40):
                        application.processEvents()
                        QtTest.QTest.qWait(10)

                def names(chooser):
                    root = chooser.file_view.rootIndex()
                    return [
                        str(
                            chooser.proxy.data(
                                chooser.proxy.index(row, 0, root),
                                QtCore.Qt.ItemDataRole.DisplayRole,
                            )
                        )
                        for row in range(chooser.proxy.rowCount(root))
                    ]

                def index_for(chooser, name):
                    root = chooser.file_view.rootIndex()
                    return next(
                        chooser.proxy.index(row, 0, root)
                        for row in range(chooser.proxy.rowCount(root))
                        if chooser.proxy.data(
                            chooser.proxy.index(row, 0, root),
                            QtCore.Qt.ItemDataRole.DisplayRole,
                        )
                        == name
                    )

                chooser = chooser_type(
                    window,
                    "Choose videos",
                    chooser_path,
                    "video",
                    multiple=True,
                )
                chooser.show()
                settle()
                self.assertEqual(names(chooser), ["a.mp4", "b.MOV", "c.mkv"])

                chooser.search_edit.setText("b.")
                settle()
                self.assertEqual(
                    names(chooser),
                    ["b.MOV"],
                    (
                        chooser.proxy.query,
                        chooser.proxy.root_path,
                        chooser.file_view.rootIndex().isValid(),
                        chooser.file_model.rowCount(
                            chooser.file_model.index(chooser.path_edit.text())
                        ),
                        chooser.proxy.rowCount(chooser.file_view.rootIndex()),
                    ),
                )
                chooser.search_edit.clear()
                settle()

                chooser.ascending_button.setChecked(False)
                settle()
                self.assertEqual(names(chooser), ["c.mkv", "b.MOV", "a.mp4"])
                chooser.list_button.click()
                self.assertEqual(
                    chooser.file_view.viewMode(),
                    QtWidgets.QListView.ViewMode.ListMode,
                )
                chooser.grid_button.click()
                self.assertEqual(
                    chooser.file_view.viewMode(),
                    QtWidgets.QListView.ViewMode.IconMode,
                )
                chooser.ascending_button.setChecked(True)
                settle()

                def click(name: str, modifier) -> None:
                    index = index_for(chooser, name)
                    point = chooser.file_view.visualRect(index).center()
                    QtTest.QTest.mouseClick(
                        chooser.file_view.viewport(),
                        QtCore.Qt.MouseButton.LeftButton,
                        modifier,
                        point,
                    )
                    application.processEvents()

                no_modifier = QtCore.Qt.KeyboardModifier.NoModifier
                click("a.mp4", no_modifier)
                click("c.mkv", QtCore.Qt.KeyboardModifier.ControlModifier)
                self.assertEqual(len(chooser.file_view.selectedIndexes()), 2)
                click("a.mp4", QtCore.Qt.KeyboardModifier.ControlModifier)
                self.assertEqual(len(chooser.file_view.selectedIndexes()), 1)
                click("a.mp4", no_modifier)
                click("c.mkv", QtCore.Qt.KeyboardModifier.ShiftModifier)
                self.assertEqual(len(chooser.file_view.selectedIndexes()), 3)

                chooser.file_view.setFocus()
                QtTest.QTest.keyClick(
                    chooser.file_view,
                    QtCore.Qt.Key.Key_A,
                    QtCore.Qt.KeyboardModifier.ControlModifier,
                )
                application.processEvents()
                self.assertEqual(len(chooser.file_view.selectedIndexes()), 3)
                QtTest.QTest.keyClick(
                    chooser.file_view,
                    QtCore.Qt.Key.Key_Return,
                )
                application.processEvents()
                self.assertEqual(
                    chooser.result(), QtWidgets.QDialog.DialogCode.Accepted
                )
                self.assertEqual(
                    {Path(path).name for path in chooser.selected_paths},
                    {"a.mp4", "b.MOV", "c.mkv"},
                )
                chooser.close()
                chooser.deleteLater()
                (chooser_path / "nested-folder").mkdir()

                single_modes = (
                    ("executable", {"player.bin"}),
                    ("database", {"backup.sqlite3"}),
                    ("folder", {"nested-folder"}),
                )
                for mode, expected in single_modes:
                    filtered = chooser_type(
                        window,
                        f"Choose {mode}",
                        chooser_path,
                        mode,
                        multiple=False,
                    )
                    filtered.show()
                    settle()
                    visible = expected
                    if mode != "folder":
                        visible = expected | {"nested-folder"}
                    self.assertEqual(set(names(filtered)), visible)
                    self.assertEqual(
                        filtered.file_view.selectionMode(),
                        QtWidgets.QAbstractItemView.SelectionMode.SingleSelection,
                    )
                    filtered.close()
                    filtered.deleteLater()

                window.task_pool.waitForDone()
                window.close()
                window.deleteLater()
                QtCore.QCoreApplication.sendPostedEvents(
                    None, QtCore.QEvent.Type.DeferredDelete
                )
                application.shutdown()
                return 0

            with (
                mock.patch.object(ReelTag, "DB_PATH", db_path),
                mock.patch.object(ReelTag, "DB_DIR", db_path.parent),
                mock.patch.object(
                    ReelTag, "LiveTagBridge", side_effect=OSError("offline")
                ),
                mock.patch.object(
                    ReelTag,
                    "generate_video_thumbnail",
                    side_effect=FileNotFoundError("preview unavailable"),
                ),
                mock.patch.object(QtWidgets.QApplication, "exec", run_test),
                mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}),
                self.assertRaises(SystemExit) as exit_context,
            ):
                ReelTagQt.main()
            self.assertEqual(exit_context.exception.code, 0)

    def test_playback_and_relocated_controls_keep_their_actions(self) -> None:
        try:
            from PySide6 import QtCore, QtWidgets

            import reeltag_core as ReelTag
            import ReelTagQt
        except ImportError as error:
            self.skipTest(f"PySide6 unavailable: {error}")

        with tempfile.TemporaryDirectory() as temporary_directory:
            db_path = Path(temporary_directory) / ".video-tags.sqlite3"
            videos = ["/videos/first.mp4", "/videos/second.mp4"]

            def run_test(application: QtWidgets.QApplication) -> int:
                window = next(
                    widget
                    for widget in application.topLevelWidgets()
                    if widget.windowTitle() == "ReelTag"
                )
                application.processEvents()
                rail = window.findChild(QtWidgets.QFrame, "workspaceRail")
                sidebar = window.findChild(QtWidgets.QFrame, "sidebar")
                results_card = window.results_stack.parentWidget()
                self.assertIsNotNone(rail)
                self.assertIsNotNone(
                    window.findChild(QtWidgets.QFrame, "resultsWorkspace")
                )
                self.assertEqual(sidebar.width(), 320)
                self.assertIs(window.player_picker.parentWidget(), sidebar)

                def button_in(parent: QtWidgets.QWidget, label: str):
                    return next(
                        button
                        for button in parent.findChildren(QtWidgets.QPushButton)
                        if button.text() == label and not button.property("navigation")
                    )

                for label in ("Choose other...", "Play all", "Add to playlist"):
                    button = button_in(sidebar, label)
                    self.assertTrue(sidebar.rect().contains(button.geometry()))
                for label in ("Shuffle", "Clear selection", "Remove from library"):
                    button_in(results_card, label)
                self.assertTrue(
                    sidebar.rect().contains(window.player_picker.geometry())
                )
                self.assertGreaterEqual(
                    window.player_picker.width(),
                    window.player_picker.fontMetrics().horizontalAdvance(
                        "System default"
                    )
                    + 35,
                )

                existing_video = db_path.parent / "existing.mp4"
                existing_video.write_bytes(b"existing")
                ReelTag.add_video_tags(db_path, str(existing_video), ["favorite"])
                window.refresh()
                self.assertEqual(window.results.rowCount(), 1)
                self.assertIs(window.results_stack.currentWidget(), window.results)
                self.assertIn("favorite", window.tag_model.stringList())
                window.tag_entry.setText("location, fav")
                self.assertEqual(
                    window.tag_completer.pathFromIndex(
                        window.tag_model.index(
                            window.tag_model.stringList().index("favorite")
                        )
                    ),
                    "location, favorite",
                )
                add_folder = next(
                    button
                    for button in window.findChildren(QtWidgets.QPushButton)
                    if button.text() == "Add folder"
                )
                scans = []
                with (
                    mock.patch.object(
                        window,
                        "_scan_folders_for_videos",
                        side_effect=lambda folders, title, atomic: scans.append(
                            (folders, title, atomic)
                        ),
                    ),
                    mock.patch.object(
                        window.chooser_type,
                        "choose_paths",
                        return_value=[str(db_path.parent)],
                    ) as choose_folder,
                ):
                    add_folder.click()
                self.assertEqual(scans, [([db_path.parent], "Add video folder", True)])
                self.assertEqual(choose_folder.call_args.args[3], "folder")
                ReelTag.remove_videos_from_library(db_path, [str(existing_video)])
                window.refresh()
                self.assertIs(window.results_stack.currentWidget(), window.empty_state)
                self.assertIn("library is empty", window.empty_state_label.text())
                empty_add = next(
                    button
                    for button in window.empty_state.findChildren(QtWidgets.QPushButton)
                    if button.accessibleName() == "Add videos to library"
                )
                with mock.patch.object(
                    window.chooser_type, "choose_paths", return_value=[]
                ) as choose_files:
                    empty_add.click()
                choose_files.assert_called_once()
                self.assertEqual(choose_files.call_args.args[3], "video")
                self.assertTrue(choose_files.call_args.kwargs["multiple"])

                window._display_videos([(path, "") for path in videos])
                selection_model = window.results.selectionModel()
                flags = (
                    QtCore.QItemSelectionModel.SelectionFlag.Select
                    | QtCore.QItemSelectionModel.SelectionFlag.Rows
                )
                selection_model.select(window.results.model().index(0, 0), flags)
                selection_model.select(window.results.model().index(1, 0), flags)
                played: list[list[str]] = []
                window._play_videos = played.append
                window.play_selected()
                self.assertEqual(played, [videos])
                played.clear()
                button_in(sidebar, "Play all").click()
                self.assertEqual(played, [videos])
                errors = []
                window._show_error = lambda title, message: errors.append(message)
                button_in(sidebar, "Add to playlist").click()
                self.assertIn("supported for VLC", errors[0])
                import_stop = threading.Event()
                import_progress = mock.Mock()
                import_progress.close.side_effect = import_stop.set
                window._video_add_failed(
                    "selected file could not be read",
                    import_progress,
                    import_stop,
                )
                self.assertIn("selected file could not be read", errors)

                with mock.patch.object(
                    window.chooser_type, "choose_paths", return_value=[]
                ) as choose_file:
                    button_in(sidebar, "Choose other...").click()
                choose_file.assert_called_once()
                self.assertEqual(choose_file.call_args.args[3], "executable")

                with (
                    mock.patch.object(
                        window.chooser_type,
                        "choose_paths",
                        return_value=[str(db_path.parent)],
                    ) as choose_relink,
                    mock.patch.object(window, "_scan_folders_for_videos") as scan_relink,
                ):
                    window.relink_videos()
                self.assertEqual(choose_relink.call_args.args[3], "folder")
                scan_relink.assert_called_once_with(
                    [db_path.parent], "Relink videos"
                )

                with mock.patch.object(
                    ReelTagQt.random, "shuffle", side_effect=list.reverse
                ):
                    button_in(results_card, "Shuffle").click()
                self.assertEqual(
                    window.results.item(0, 0).data(QtCore.Qt.ItemDataRole.UserRole),
                    videos[1],
                )
                window.results.selectRow(0)
                self.assertTrue(window.selected_paths())
                button_in(results_card, "Clear selection").click()
                self.assertFalse(window.selected_paths())
                window.results.selectRow(0)
                with mock.patch.object(
                    QtWidgets.QMessageBox,
                    "question",
                    return_value=QtWidgets.QMessageBox.StandardButton.No,
                ) as confirm:
                    button_in(results_card, "Remove from library").click()
                confirm.assert_called_once()
                window.task_pool.waitForDone()

                stop = threading.Event()
                progress = QtWidgets.QProgressDialog("Adding", "Cancel", 0, 0, window)
                progress.canceled.connect(stop.set)
                progress.show()
                with mock.patch.object(window, "_show_error") as show_error:
                    window._video_add_failed("unreadable file", progress, stop)
                show_error.assert_called_once_with(
                    "Could not add videos", "unreadable file"
                )

                stop = threading.Event()
                progress = QtWidgets.QProgressDialog("Scan", "Cancel", 0, 0, window)
                progress.canceled.connect(stop.set)
                progress.show()
                with mock.patch.object(window, "_show_info") as show_info:
                    window._relink_finished(ReelTag.RelinkResult(), progress, stop)
                self.assertEqual(show_info.call_args.args[0], "Scan complete")
                self.assertTrue(
                    show_info.call_args.args[1].startswith("Scan complete:")
                )
                window.task_pool.waitForDone()

                queued = mock.Mock()
                with mock.patch.object(window.task_pool, "clear") as clear:
                    clear.side_effect = lambda: queued(window._closing.is_set())
                    window.close()
                queued.assert_called_once_with(True)
                return 0

            with (
                mock.patch.object(ReelTag, "DB_PATH", db_path),
                mock.patch.object(ReelTag, "DB_DIR", db_path.parent),
                mock.patch.object(
                    ReelTag, "LiveTagBridge", side_effect=OSError("offline")
                ),
                mock.patch.object(
                    ReelTag,
                    "generate_video_thumbnail",
                    side_effect=FileNotFoundError("preview unavailable"),
                ),
                mock.patch.object(QtWidgets.QApplication, "exec", run_test),
                mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}),
                self.assertRaises(SystemExit) as exit_context,
            ):
                ReelTagQt.main()

            self.assertEqual(exit_context.exception.code, 0)

    def test_qt_frontend_uses_updated_typography_scale(self) -> None:
        project = Path(__file__).resolve().parents[1]
        source = (project / "ReelTagQt.py").read_text(encoding="utf-8")

        self.assertIn("font-size: 14pt;", source)
        self.assertIn("font-size: 24pt;", source)
        self.assertIn("font-size: 21pt;", source)
        self.assertIn("font-size: 13pt;", source)
        self.assertNotIn("font-size: 28pt;", source)

    def test_compatibility_entry_point_has_no_tkinter(self) -> None:
        project = Path(__file__).resolve().parents[1]
        source = (project / "ReelTag.py").read_text(encoding="utf-8")

        self.assertIn("from ReelTagQt import main", source)
        self.assertNotIn("tkinter", source.casefold())

    def test_portable_builder_packages_qt_and_its_icon(self) -> None:
        project = Path(__file__).resolve().parents[1]
        source = (project / "build-portable.py").read_text(encoding="utf-8")
        requirements = (project / "requirements-build.txt").read_text(encoding="utf-8")

        self.assertIn('PROJECT_DIR / "ReelTagQt.py"', source)
        self.assertIn('PROJECT_DIR / "assets" / "ReelTag.png"', source)
        self.assertIn('PROJECT_DIR / "assets" / "ReelTag.ico"', source)
        self.assertIn('PROJECT_DIR / "assets" / "ReelTag.icns"', source)
        self.assertIn("remove any old reeltag.lua", source)
        self.assertIn("-r requirements-qt.txt", requirements)
        self.assertIn('("windows", "linux", "darwin")', source)

        qt_source = (project / "ReelTagQt.py").read_text(encoding="utf-8")
        self.assertIn('setDesktopFileName("reeltag")', qt_source)

    def test_platform_icons_match_runtime_artwork(self) -> None:
        try:
            from PySide6 import QtCore, QtGui
        except ImportError as error:
            self.skipTest(f"PySide6 unavailable: {error}")

        assets = Path(__file__).resolve().parents[1] / "assets"
        image = QtGui.QImage(str(assets / "ReelTag.png"))
        self.assertFalse(image.isNull())

        ico = (assets / "ReelTag.ico").read_bytes()
        reserved, kind, count = struct.unpack_from("<HHH", ico)
        self.assertEqual((reserved, kind), (0, 1))
        sizes = set()
        largest = None
        for index in range(count):
            width, height, _, _, _, _, length, offset = struct.unpack_from(
                "<BBBBHHII", ico, 6 + index * 16
            )
            size = (width or 256, height or 256)
            sizes.add(size)
            if size == (256, 256):
                largest = QtGui.QImage.fromData(ico[offset : offset + length])
        self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= sizes)
        self.assertIsNotNone(largest)
        self.assertFalse(largest.isNull())
        scaled = image.scaled(
            256,
            256,
            QtCore.Qt.AspectRatioMode.IgnoreAspectRatio,
            QtCore.Qt.TransformationMode.SmoothTransformation,
        )
        differences = []
        for y in range(0, 256, 4):
            for x in range(0, 256, 4):
                actual, expected = largest.pixelColor(x, y), scaled.pixelColor(x, y)
                differences.extend(
                    abs(a - b) for a, b in zip(actual.getRgb(), expected.getRgb())
                )
        self.assertLess(sum(differences) / len(differences), 3)

        icns = (assets / "ReelTag.icns").read_bytes()
        self.assertEqual(icns[:4], b"icns")
        self.assertEqual(struct.unpack_from(">I", icns, 4)[0], len(icns))
        offset = 8
        mac_image = None
        while offset < len(icns):
            kind, length = struct.unpack_from(">4sI", icns, offset)
            self.assertGreaterEqual(length, 8)
            self.assertLessEqual(offset + length, len(icns))
            if kind == b"ic10":
                mac_image = QtGui.QImage.fromData(icns[offset + 8 : offset + length])
            offset += length
        self.assertEqual(offset, len(icns))
        self.assertIsNotNone(mac_image)
        self.assertFalse(mac_image.isNull())
        self.assertEqual(mac_image, image)
