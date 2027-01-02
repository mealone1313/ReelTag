# ReelTag layout previews

This directory is a standalone visual prototype. It does not import or read
ReelTag's database, configuration, media files, paths, hashes, or personal
metadata. Every filename and tag in the prototype is synthetic.

The **Cut list** (`Alt+2`) direction was selected for the production Qt layout.
The other two concepts remain in this preview lab as recoverable design backups:
use the top switcher or `Alt+1` / `Alt+3` to revisit them.

An offscreen capture of the selected native Qt layout is archived at
`screenshots/alt-2-cut-list.png`. It uses synthetic filenames only.

The themed production file chooser is captured at
`screenshots/custom-file-chooser.png`. Its file names and thumbnails are
synthetic and do not represent any user library.

## Launch

From the repository root:

```bash
python3 -m http.server 8000 --directory previews
```

Open `http://localhost:8000/` in a browser. No package installation, build, or
network access is required.

## Compare the concepts

Use the three buttons in the top bar:

1. **Screening room** — media-first posters and a persistent player/tag inspector.
2. **Cut list** — a compact result table with bulk actions and a dense inspector.
3. **Curator's desk** — a spacious editorial shelf with curation notes and a calmer workflow.

`Alt+1`, `Alt+2`, and `Alt+3` switch layouts from the keyboard. The sun icon
switches between ReelTag's cinema palette and its electric-dark appearance.

Search, category filtering, selection, quick and bulk tagging, play previews,
synthetic imports, relinking, and result status updates are interactive. They
only mutate in-memory preview data and reset when the page is refreshed.

Nothing in `previews/` is wired into the production application.
