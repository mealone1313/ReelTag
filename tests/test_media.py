import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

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
