import unittest
from pathlib import Path


class PortableWorkflowTests(unittest.TestCase):
    def test_windows_build_uses_chocolatey_package_binaries(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow = (project / ".github" / "workflows" / "portable-builds.yml").read_text(
            encoding="utf-8"
        )

        self.assertIn("Join-Path $env:ChocolateyInstall 'lib/ffmpeg/tools'", workflow)
        self.assertIn("-Filter ffmpeg.exe -File -Recurse", workflow)
        self.assertIn("$ffmpeg.Count -ne 1", workflow)
        self.assertIn("Join-Path $ffmpeg[0].DirectoryName 'ffprobe.exe'", workflow)
        self.assertIn("--require-ffmpeg --ffmpeg-dir $ffmpeg[0].DirectoryName", workflow)
        self.assertIn("if: runner.os == 'Linux'", workflow)

    def test_build_matrix_targets_windows_and_linux_only(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow_path = project / ".github" / "workflows" / "portable-builds.yml"
        workflow = workflow_path.read_text(encoding="utf-8")

        self.assertIn("os: windows-latest", workflow)
        self.assertIn("os: ubuntu-latest", workflow)
        self.assertEqual(workflow.count("            os:"), 2)
        self.assertNotIn("macOS", workflow)
        self.assertNotIn("macos", workflow)

    def test_portable_packages_are_archived_with_complete_contents(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow = (project / ".github" / "workflows" / "portable-builds.yml").read_text(
            encoding="utf-8"
        )

        self.assertIn("find dist -mindepth 1 -maxdepth 1 -type d", workflow)
        self.assertIn('tar -czf "Reeltag-Linux-x64.tar.gz"', workflow)
        self.assertIn("Compress-Archive", workflow)
        self.assertIn("Reeltag-Linux-x64.tar.gz", workflow)
        self.assertIn("Reeltag-Windows-x64.zip", workflow)


if __name__ == "__main__":
    unittest.main()
