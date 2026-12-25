import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path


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
            data_home = Path(home) / "xdg-data"
            environment["XDG_DATA_HOME"] = str(data_home)
            Path(home, "Desktop").mkdir()
            old_desktop = data_home / "applications"
            old_desktop.mkdir(parents=True)
            (old_desktop / "reeltag-qt.desktop").write_text(
                "[Desktop Entry]\nName=Old Reeltag Qt\n", encoding="utf-8"
            )
            old_app_dir = Path(home) / ".local" / "opt" / "reeltag"
            old_app_dir.mkdir(parents=True)
            (old_app_dir / "reeltag.py").write_text(
                "# old Tkinter entry point\n", encoding="utf-8"
            )
            (Path(home) / "Desktop" / "Reeltag Qt.desktop").write_text(
                "[Desktop Entry]\nName=Old Reeltag Qt\n", encoding="utf-8"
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
            desktop_file = (
                data_home / "applications" / "reeltag.desktop"
            )
            installed_app = Path(home) / ".local" / "opt" / "reeltag" / "ReelTagQt.py"
            installed_core = (
                Path(home) / ".local" / "opt" / "reeltag" / "reeltag_core.py"
            )
            installed_launcher = (
                Path(home) / ".local" / "opt" / "reeltag" / "launch-reeltag-qt.sh"
            )
            python_executable = (
                Path(home)
                / ".local"
                / "opt"
                / "reeltag"
                / "python-executable"
            )
            python_path = (
                Path(home) / ".local" / "opt" / "reeltag" / "python-path"
            )
            contents = desktop_file.read_text(encoding="utf-8")
            self.assertIn(f'Exec={installed_launcher}', contents)
            self.assertTrue(installed_app.is_file())
            self.assertTrue(installed_core.is_file())
            self.assertTrue(installed_launcher.is_file())
            self.assertEqual(
                Path(
                    python_executable.read_text(encoding="utf-8").strip()
                ).resolve(),
                Path(sys.executable).resolve(),
            )
            self.assertTrue(python_path.read_text(encoding="utf-8").strip())
            self.assertTrue(
                (
                    Path(home)
                    / ".local"
                    / "opt"
                    / "reeltag"
                    / "assets"
                    / "reeltag.png"
                ).is_file()
            )
            self.assertTrue(Path(home, "Desktop", "Reeltag.desktop").is_file())
            self.assertFalse(
                (data_home / "applications" / "reeltag-qt.desktop").exists()
            )
            self.assertFalse((old_app_dir / "reeltag.py").exists())
            self.assertFalse(
                (Path(home) / "Desktop" / "Reeltag Qt.desktop").exists()
            )

    def test_qt_launcher_uses_recorded_python_and_replaces_stale_log(self) -> None:
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as home:
            app_dir = Path(home) / ".local" / "opt" / "reeltag"
            app_dir.mkdir(parents=True)
            launcher = app_dir / "launch-reeltag-qt.sh"
            launcher.write_bytes(
                (project / "launch-reeltag-qt.sh").read_bytes()
            )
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
                "latest startup failure\n"
                "python path: /custom/python/site-packages\n",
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
                    self.fail(
                        "Qt frontend exited during startup: " + error_output
                    )
            finally:
                process.terminate()
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()

            database = (
                Path(temporary_directory)
                / "data"
                / "reeltag"
                / ".video-tags.sqlite3"
            )
            self.assertTrue(database.is_file())

    def test_play_selected_plays_every_selected_result(self) -> None:
        try:
            from PySide6 import QtCore, QtWidgets
            import reeltag_core as ReelTag
            import ReelTagQt
        except ImportError as error:
            self.skipTest(f"PySide6 unavailable: {error}")

        with tempfile.TemporaryDirectory() as temporary_directory:
            db_path = Path(temporary_directory) / ".video-tags.sqlite3"
            selected = ["/videos/first.mp4", "/videos/second.mp4"]

            def run_test(application: QtWidgets.QApplication) -> int:
                window = next(
                    widget
                    for widget in application.topLevelWidgets()
                    if widget.windowTitle() == "Reeltag"
                )
                selected_size = ReelTag.DEFAULT_FONT_SIZE_PT - 2
                window.font_size_spin.setValue(selected_size)
                self.assertEqual(window.font_size, selected_size)
                self.assertIn(
                    f"font-size: {selected_size}pt;", window.styleSheet()
                )
                self.assertIn(
                    f"font-size: {selected_size + 10}pt;",
                    window.styleSheet(),
                )
                self.assertEqual(
                    ReelTag.load_font_size_preference(), selected_size
                )
                window._display_videos(
                    [(path, "") for path in selected]
                )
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

                self.assertEqual(played, [selected])
                window.close()
                return 0

            with (
                mock.patch.object(ReelTag, "DB_PATH", db_path),
                mock.patch.object(ReelTag, "DB_DIR", db_path.parent),
                mock.patch.object(
                    ReelTag, "LiveTagBridge", side_effect=OSError("offline")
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

        self.assertIn("font-size: {self.font_size}pt;", source)
        self.assertIn("font-size: {self.font_size + 10}pt;", source)
        self.assertIn("font-size: {self.font_size + 7}pt;", source)
        self.assertIn("font-size: {self.font_size - 1}pt;", source)
        self.assertNotIn("font-size: 28pt;", source)

    def test_compatibility_entry_point_has_no_tkinter(self) -> None:
        project = Path(__file__).resolve().parents[1]
        source = (project / "ReelTag.py").read_text(encoding="utf-8")

        self.assertIn("from ReelTagQt import main", source)
        self.assertNotIn("tkinter", source.casefold())

    def test_portable_builder_packages_qt_and_its_icon(self) -> None:
        project = Path(__file__).resolve().parents[1]
        source = (project / "build-portable.py").read_text(encoding="utf-8")
        requirements = (project / "requirements-build.txt").read_text(
            encoding="utf-8"
        )

        self.assertIn('PROJECT_DIR / "ReelTagQt.py"', source)
        self.assertIn('PROJECT_DIR / "assets" / "reeltag.png"', source)
        self.assertIn("-r requirements-qt.txt", requirements)
        self.assertIn('("windows", "linux", "darwin")', source)
