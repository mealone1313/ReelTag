import unittest
from pathlib import Path


PREVIEW_DIR = Path(__file__).resolve().parent
INDEX = (PREVIEW_DIR / "index.html").read_text(encoding="utf-8")
SCRIPT = (PREVIEW_DIR / "app.js").read_text(encoding="utf-8")
README = (PREVIEW_DIR / "README.md").read_text(encoding="utf-8")


class PreviewContractTests(unittest.TestCase):
    def test_all_three_layouts_are_available(self):
        for layout in ("screening", "workspace", "editorial"):
            self.assertIn(f'data-layout="{layout}"', INDEX)
        for renderer in (
            "renderScreening",
            "renderWorkspace",
            "renderEditorial",
        ):
            self.assertIn(f"function {renderer}", SCRIPT)
        self.assertIn('layout: "workspace"', SCRIPT)
        self.assertIn(
            'class="concept-button is-active" data-layout="workspace"',
            INDEX,
        )

    def test_each_layout_keeps_the_shared_workflow_controls(self):
        renderers = {
            name: SCRIPT[SCRIPT.index(f"function {name}()"):SCRIPT.index(next_name)]
            for name, next_name in (
                ("renderScreening", "function renderWorkspace"),
                ("renderWorkspace", "function renderEditorial"),
                ("renderEditorial", "function render("),
            )
        }
        for name, source in renderers.items():
            self.assertIn('data-action="add"', source, name)
            self.assertIn("quickTagMarkup()", source, name)
            self.assertIn('data-action="relink"', source, name)
            self.assertIn("statusMarkup()", source, name)
            self.assertRegex(source, r"searchField\(\)", name)

        self.assertIn("playerMarkup(video)", renderers["renderWorkspace"])
        self.assertIn("data-action=\"toggle-play\"", renderers["renderEditorial"])
        self.assertIn("playerMarkup(video)", renderers["renderScreening"])

    def test_preview_uses_only_synthetic_in_memory_data(self):
        self.assertNotIn("reeltag_core", SCRIPT.lower())
        self.assertNotIn("fetch(", SCRIPT.lower())
        self.assertNotIn("XMLHttpRequest", SCRIPT)
        self.assertIn("Synthetic_Import", SCRIPT)
        self.assertIn("synthetic preview data only", SCRIPT)

    def test_readme_documents_the_entry_point_and_switching(self):
        self.assertIn("python3 -m http.server 8000 --directory previews", README)
        self.assertIn("Alt+1", README)
        self.assertIn("Alt+2", README)
        self.assertIn("Alt+3", README)


if __name__ == "__main__":
    unittest.main()
