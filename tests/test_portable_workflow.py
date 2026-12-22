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
        self.assertIn("if: runner.os != 'Windows'", workflow)

    def test_macos_intel_build_checks_homebrew_tools_after_install(self) -> None:
        project = Path(__file__).resolve().parents[1]
        workflow_path = project / ".github" / "workflows" / "portable-builds.yml"
        workflow = workflow_path.read_text(encoding="utf-8")

        self.assertIn("name: macOS Intel", workflow)
        self.assertIn("os: macos-15-intel", workflow)
        self.assertIn("brew install ffmpeg dylibbundler", workflow)
        self.assertIn("brew list --versions ffmpeg dylibbundler", workflow)
        self.assertIn('for tool in ffmpeg ffprobe dylibbundler; do', workflow)
        self.assertIn('command -v "$tool"', workflow)


if __name__ == "__main__":
    unittest.main()
