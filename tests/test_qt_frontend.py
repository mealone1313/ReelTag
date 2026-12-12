import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


class QtFrontendSmokeTests(unittest.TestCase):
    def test_linux_installer_creates_qt_desktop_launcher(self) -> None:
        try:
            import PySide6  # noqa: F401
        except ImportError as error:
            self.skipTest(f"PySide6 unavailable: {error}")

        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as home:
            environment = os.environ.copy()
            environment["HOME"] = home
            data_home = Path(home) / "xdg-data"
            environment["XDG_DATA_HOME"] = str(data_home)
            Path(home, "Desktop").mkdir()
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
                data_home / "applications" / "reeltag-qt.desktop"
            )
            installed_app = Path(home) / ".local" / "opt" / "reeltag" / "ReelTagQt.py"
            installed_launcher = (
                Path(home) / ".local" / "opt" / "reeltag" / "launch-reeltag-qt.sh"
            )
            contents = desktop_file.read_text(encoding="utf-8")
            self.assertIn(f'Exec={installed_launcher}', contents)
            self.assertTrue(installed_app.is_file())
            self.assertTrue(installed_launcher.is_file())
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
            self.assertTrue(Path(home, "Desktop", "Reeltag Qt.desktop").is_file())

    def test_qt_frontend_starts_without_tkinter_ui(self) -> None:
        try:
            import PySide6  # noqa: F401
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
