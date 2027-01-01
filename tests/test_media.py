import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import reeltag_core as ReelTag


class ThumbnailGenerationTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg unavailable")
    def test_thumbnail_is_generated_in_memory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            for extension in (".mp4", ".mov", ".mkv"):
                with self.subTest(extension=extension):
                    video = root / f"video{extension}"
                    subprocess.run(
                        [
                            shutil.which("ffmpeg"),
                            "-hide_banner",
                            "-loglevel",
                            "error",
                            "-f",
                            "lavfi",
                            "-i",
                            "color=c=red:s=64x64:d=2",
                            "-y",
                            str(video),
                        ],
                        check=True,
                        capture_output=True,
                    )

                    thumbnail = ReelTag.generate_video_thumbnail(str(video))

                    self.assertTrue(thumbnail.startswith(b"\x89PNG\r\n\x1a\n"))
                    self.assertEqual(
                        {path.name for path in root.iterdir()},
                        {
                            f"video{suffix}"
                            for suffix in (".mp4", ".mov", ".mkv")
                            if (root / f"video{suffix}").exists()
                        },
                    )


class WindowsMediaPathTests(unittest.TestCase):
    def test_windows_file_uri_decodes_drive_path_without_posix_resolution(self) -> None:
        uri = "file:///C:/Videos/My%20Clip%20%231.mp4"
        self.assertEqual(
            ReelTag.file_uri_to_path(uri),
            r"C:\Videos\My Clip #1.mp4",
        )
        with mock.patch.object(Path, "is_file", return_value=True):
            self.assertEqual(
                ReelTag.video_path_from_media_uri(uri),
                r"C:\Videos\My Clip #1.mp4",
            )

    def test_windows_paths_normalize_and_round_trip_as_file_uris(self) -> None:
        path = r"C:\Videos\My Clip #1.mp4"
        uri = ReelTag.media_path_to_uri(path)
        self.assertEqual(uri, "file:///C:/Videos/My%20Clip%20%231.mp4")
        self.assertEqual(ReelTag.normalize_media_path(path), path)
        self.assertEqual(ReelTag.normalize_media_path(uri), path)

    def test_player_uses_windows_uri_when_command_uses_uri_slot(self) -> None:
        path = r"D:\Recordings\Clip.mp4"
        self.assertEqual(
            ReelTag.build_player_argv(("vlc", "@@u"), [path]),
            ["vlc", "@@u", "file:///D:/Recordings/Clip.mp4", "@@"],
        )


class CombinedRuntimeTests(unittest.TestCase):
    def test_combined_runtime_reports_successes_and_unavailable_files(self) -> None:
        paths = ["/videos/one.mp4", "/videos/two.mp4", "/videos/missing.mp4"]
        durations = {paths[0]: 65.0, paths[1]: 125.0}

        def duration(path: str) -> float:
            if path not in durations:
                raise FileNotFoundError(path)
            return durations[path]

        with mock.patch.object(ReelTag, "probe_video_duration", side_effect=duration):
            result = ReelTag.combined_video_runtime(paths + [paths[0]])

        self.assertEqual(result, ReelTag.CombinedRuntime(190.0, 2, 1))
        self.assertEqual(ReelTag.format_video_runtime(result.seconds), "3:10")

    def test_combined_runtime_stops_probing_when_cancelled(self) -> None:
        stop = threading.Event()

        def duration(_path: str) -> float:
            stop.set()
            return 10.0

        with mock.patch.object(
            ReelTag, "probe_video_duration", side_effect=duration
        ) as probe:
            with self.assertRaises(ReelTag.ImportCancelled):
                ReelTag.combined_video_runtime(["one.mp4", "two.mp4"], stop)

        probe.assert_called_once_with("one.mp4")

    def test_combined_runtime_honors_cancellation(self) -> None:
        stop = threading.Event()
        stop.set()
        with mock.patch.object(ReelTag, "probe_video_duration") as probe:
            with self.assertRaises(ReelTag.ImportCancelled):
                ReelTag.combined_video_runtime(["video.mp4"], stop)
        probe.assert_not_called()
