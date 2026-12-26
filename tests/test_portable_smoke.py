import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import smoke_portable


class PortableSmokeTests(unittest.TestCase):
    def create_package(self, root: Path) -> Path:
        suffix = ".exe" if os.name == "nt" else ""
        for name in (
            f"Reeltag{suffix}",
            ".reeltag-portable",
            "VLC-extension/reeltag.lua",
            "_internal/assets/reeltag.png",
            f"tools/ffmpeg{suffix}",
            f"tools/ffprobe{suffix}",
        ):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        return root

    def test_missing_package_files_fail_before_launch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "missing files"):
                smoke_portable.smoke_test(Path(directory))

    def test_early_app_exit_fails_and_reports_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            package = self.create_package(Path(directory))
            process = mock.Mock(returncode=1)
            process.poll.return_value = 1
            with (
                mock.patch.object(smoke_portable.subprocess, "run") as run,
                mock.patch.object(
                    smoke_portable.subprocess, "Popen", return_value=process
                ),
                self.assertRaisesRegex(RuntimeError, "exited during startup"),
            ):
                smoke_portable.smoke_test(package)
            self.assertEqual(run.call_count, 2)
            process.poll.assert_called()

    def test_initialized_app_is_stopped_after_startup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            package = self.create_package(Path(directory))
            process = mock.Mock()
            process.poll.return_value = None

            def start(*args, **kwargs):
                database = (
                    Path(kwargs["env"]["REELTAG_PORTABLE_ROOT"])
                    / "ReeltagData"
                    / ".video-tags.sqlite3"
                )
                database.parent.mkdir(parents=True)
                database.touch()
                return process

            with (
                mock.patch.dict(os.environ, {"LD_LIBRARY_PATH": "/host/python/lib"}),
                mock.patch.object(smoke_portable.subprocess, "run"),
                mock.patch.object(
                    smoke_portable.subprocess, "Popen", side_effect=start
                ) as popen,
                mock.patch.object(
                    smoke_portable.time, "monotonic", side_effect=[0, 0, 0, 1, 4]
                ),
                mock.patch.object(smoke_portable.time, "sleep"),
            ):
                smoke_portable.smoke_test(package)
            self.assertNotIn("LD_LIBRARY_PATH", popen.call_args.kwargs["env"])
            process.terminate.assert_called_once()
            process.wait.assert_called_once()

    @unittest.skipIf(os.name == "nt", "Executable script fixture requires Unix")
    def test_runs_a_portable_process_with_isolated_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            package = self.create_package(Path(directory))
            executable = package / "Reeltag"
            executable.write_text(
                f"#!{sys.executable}\n"
                "import os, pathlib, time\n"
                "data = pathlib.Path(os.environ['REELTAG_PORTABLE_ROOT']) / 'ReeltagData'\n"
                "data.mkdir()\n"
                "(data / '.video-tags.sqlite3').touch()\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            executable.chmod(0o755)
            for name in ("ffmpeg", "ffprobe"):
                tool = package / "tools" / name
                tool.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                tool.chmod(0o755)
            smoke_portable.smoke_test(package)
            self.assertFalse((package / "ReeltagData").exists())
