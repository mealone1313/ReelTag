import unittest
from pathlib import Path


class PortableWorkflowTests(unittest.TestCase):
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
