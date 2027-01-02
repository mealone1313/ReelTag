const preview = document.querySelector("#preview");
const toast = document.querySelector("#toast");

const videos = [
  { id: 1, name: "Midnight_Train_Take_04.mkv", category: "Cinema", duration: "04:18", date: "Dec 18, 2026", tags: ["night", "city", "soundtrack"], status: "Available", scene: "midnight", note: "Cool city movement with a warm platform pull." },
  { id: 2, name: "Wild_Coast_B-Roll.mp4", category: "Travel", duration: "02:41", date: "Dec 11, 2026", tags: ["ocean", "outdoors", "b-roll"], status: "Available", scene: "coast", note: "Airy coastal material for a slower sequence." },
  { id: 3, name: "Cafe_Window_Study.mov", category: "Essays", duration: "01:52", date: "Dec 03, 2026", tags: ["people", "interior", "ambient"], status: "Available", scene: "cafe", note: "A quiet observation with warm window light." },
  { id: 4, name: "Studio_Setup_Timelapse.mp4", category: "Behind the scenes", duration: "00:37", date: "Nov 26, 2026", tags: ["studio", "process", "timelapse"], status: "Available", scene: "studio", note: "Useful transition material for process stories." },
  { id: 5, name: "Neon_Street_Test_v2.mp4", category: "Cinema", duration: "03:09", date: "Nov 22, 2026", tags: ["night", "neon", "color test"], status: "Relink needed", scene: "neon", note: "The color test at the bottom of the project." },
  { id: 6, name: "Archive_Interview_02.mov", category: "Essays", duration: "12:46", date: "Nov 14, 2026", tags: ["interview", "archive", "friends"], status: "Available", scene: "interview", note: "A clear interview master with room tone at both ends." },
  { id: 7, name: "Mountain_Drone_Pass.mp4", category: "Travel", duration: "01:24", date: "Oct 30, 2026", tags: ["mountain", "aerial", "travel"], status: "Available", scene: "mountain", note: "A broad establishing shot with a slow reveal." },
  { id: 8, name: "Market_Sequence_01.m4v", category: "Cinema", duration: "05:12", date: "Oct 21, 2026", tags: ["market", "food", "people"], status: "Available", scene: "market", note: "Close, lively coverage from the opening montage." },
];

const state = {
  layout: "workspace",
  theme: "cinema",
  query: "",
  category: "All categories",
  activeId: 1,
  selected: new Set([1]),
  playing: false,
  addedCount: 0,
  status: "Ready. Showing synthetic preview data only.",
};

const escapeHtml = (value) =>
  String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");

const activeVideo = () => videos.find((video) => video.id === state.activeId) || videos[0];

function filteredVideos() {
  const terms = state.query.toLowerCase().split(",").map((term) => term.trim()).filter(Boolean);
  return videos.filter((video) => {
    const inCategory = state.category === "All categories" || video.category === state.category;
    const haystack = `${video.name} ${video.category} ${video.tags.join(" ")}`.toLowerCase();
    const matches = terms.length === 0 || terms.some((term) => haystack.includes(term));
    return inCategory && matches;
  });
}

function tagMarkup(video, limit = 3) {
  return video.tags.slice(0, limit).map((tag) => `<span class="tag">${escapeHtml(tag)}</span>`).join("");
}

function availabilityMarkup(video) {
  return `<span class="availability ${video.status === "Available" ? "" : "missing"}">${escapeHtml(video.status)}</span>`;
}

function searchField() {
  return `
    <div class="field-wrap">
      <svg class="field-icon" viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="10.5" cy="10.5" r="6.5" fill="none" stroke="currentColor" stroke-width="2"/>
        <path d="m16 16 4 4" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="2"/>
      </svg>
      <input class="field search-input" type="search" value="${escapeHtml(state.query)}"
        placeholder="Search tags or filenames" aria-label="Search tags or filenames">
    </div>`;
}

function categorySelect() {
  const categories = ["All categories", ...new Set(videos.map((video) => video.category))];
  return `<select class="select category-select" aria-label="Filter by category">
    ${categories.map((category) => `<option ${category === state.category ? "selected" : ""}>${escapeHtml(category)}</option>`).join("")}
  </select>`;
}

function playerMarkup(video, className = "") {
  return `
    <div class="mini-player thumb ${video.scene} ${className}" aria-label="Preview frame for ${escapeHtml(video.name)}">
      <button class="play-glyph" data-action="toggle-play" aria-label="${state.playing ? "Pause" : "Play"} preview"></button>
    </div>
    <div class="player-title">${escapeHtml(video.name)}</div>
    <div class="playback-controls">
      <button class="button compact ghost" data-action="toggle-play">${state.playing ? "Pause" : "Play"}</button>
      <div class="scrubber" aria-label="Preview timeline"><span></span></div>
      <span class="muted" style="font-size:10px">${state.playing ? "01:37" : "00:00"} / ${video.duration}</span>
    </div>`;
}

function quickTagMarkup() {
  return `
    <form class="tag-form" data-form="tag">
      <input class="field tag-input" placeholder="Enter comma-separated tags" aria-label="Comma-separated tags">
      <div class="button-row">
        <button class="button primary compact" type="submit">Add tags</button>
        <button class="button compact ghost" type="button" data-action="remove-tags">Remove</button>
      </div>
    </form>`;
}

function statusMarkup() {
  return `
    <footer class="app-status">
      <span>${escapeHtml(state.status)}</span>
      <span>Results: ${filteredVideos().length} videos · ${state.selected.size} selected</span>
      <span>Theme: ${state.theme === "cinema" ? "Cinema dark" : "Electric dark"}</span>
    </footer>`;
}

function renderScreening() {
  const results = filteredVideos();
  const video = activeVideo();
  const shelf = results.slice(0, 6);
  preview.innerHTML = `
    <section class="screening-shell" aria-label="Screening room layout">
      <aside class="screening-rail">
        <div class="rail-brand">RT ReelTag</div>
        <nav class="rail-nav" aria-label="Library navigation">
          <button class="rail-link is-active" data-action="clear">Library</button>
          <button class="rail-link" data-action="add">Add videos</button>
          <button class="rail-link" data-action="add-folder">Add folder</button>
          <button class="rail-link" data-action="focus-tags">Tags</button>
          <button class="rail-link" data-action="play-all">Play all</button>
          <button class="rail-link" data-action="relink">Relink videos</button>
        </nav>
        <div class="rail-library">
          <span class="muted" style="font-size:10px">LIBRARY</span>
          <strong>${videos.length}</strong>
          <span class="muted" style="font-size:10px">videos indexed</span>
        </div>
      </aside>
      <div class="screening-stage">
        <header class="screening-header">
          <div>
            <h1>Your screening room</h1>
            <p>Browse the moment, not a spreadsheet.</p>
          </div>
          <div class="screening-top-actions">
            <select class="select" aria-label="Media player">
              <option>System default</option>
              <option>VLC</option>
            </select>
            <button class="button primary" data-action="add">+ Add videos</button>
          </div>
        </header>
        <div class="screening-tools">
          ${searchField()}
          ${categorySelect()}
          <button class="button primary" data-action="search">Search</button>
          <button class="button ghost" data-action="clear">Clear</button>
        </div>
        <div class="screening-composition">
          <div class="screening-feature">
            <button class="feature-frame thumb ${video.scene}" data-action="select-video" data-id="${video.id}" aria-label="Open ${escapeHtml(video.name)}">
              <span class="play-glyph" aria-hidden="true"></span>
              <span class="feature-copy">
                <span class="feature-kicker">Now in focus · ${escapeHtml(video.category)}</span>
                <h2>${escapeHtml(video.name.replaceAll("_", " "))}</h2>
                <p>${video.duration} · ${escapeHtml(video.tags.join(" / "))} · ${escapeHtml(video.status)}</p>
              </span>
            </button>
            <div class="screening-shelf">
              <div class="section-heading">
                <h2>Search results</h2>
                <span class="muted" style="font-size:10px">${results.length} clips · combined runtime 31:59</span>
              </div>
              <div class="media-strip">
                ${shelf.length ? shelf.map((item) => `
                  <button class="media-tile ${state.selected.has(item.id) ? "is-selected" : ""}"
                    data-action="select-video" data-id="${item.id}" aria-pressed="${state.selected.has(item.id)}">
                    <div class="thumb ${item.scene}">
                      <span class="tile-check">${state.selected.has(item.id) ? "✓" : ""}</span>
                    </div>
                    <div class="tile-info">
                      <strong>${escapeHtml(item.name)}</strong>
                      <span>${escapeHtml(item.category)} · ${item.duration}</span>
                    </div>
                  </button>`).join("") : `<div class="empty-results">No synthetic videos match.</div>`}
              </div>
            </div>
          </div>
          <aside class="media-inspector">
            <div class="inspector-top">
              <h2>Media player</h2>
              <span class="muted" style="font-size:10px">Preview state only</span>
            </div>
            ${playerMarkup(video)}
            <div class="quick-tag">
              <h3>Quick tagging <span class="muted">· ${state.selected.size} selected</span></h3>
              ${quickTagMarkup()}
            </div>
          </aside>
        </div>
        ${statusMarkup()}
      </div>
    </section>`;
}

function renderWorkspace() {
  const results = filteredVideos();
  const video = activeVideo();
  preview.innerHTML = `
    <section class="workspace-shell" aria-label="Cut list productivity layout">
      <aside class="workspace-rail" aria-label="Workspace navigation">
        <div class="workspace-mark">RT</div>
        <button class="workspace-icon is-active" data-action="clear" title="Library">LIB</button>
        <button class="workspace-icon" data-action="add" title="Add videos">ADD</button>
        <button class="workspace-icon" data-action="focus-tags" title="Quick tagging">TAG</button>
        <button class="workspace-icon" data-action="play-all" title="Play results">PLAY</button>
        <button class="workspace-icon" data-action="relink" title="Relink videos">LINK</button>
        <button class="workspace-icon" data-action="toggle-theme" title="Toggle theme">THEME</button>
      </aside>
      <div class="workspace-main">
        <header class="workspace-heading">
          <div class="workspace-title">
            <h1>Library queue</h1>
            <p>Search, select, tag, and play without leaving the table.</p>
          </div>
          <button class="button primary compact" data-action="add">+ Add videos</button>
        </header>
        <div class="workspace-toolbar">
          ${searchField()}
          ${categorySelect()}
          <button class="button primary" data-action="search">Find</button>
        </div>
        <div class="bulk-actions">
          <span><strong style="color:var(--text)">${state.selected.size}</strong> selected · ${results.length} results</span>
          <div class="bulk-buttons">
            <button class="button compact ghost" data-action="select-all">Select all</button>
            <button class="button compact ghost" data-action="clear-selection">Clear selection</button>
            <button class="button compact" data-action="play-all">Play selected</button>
            <button class="button compact" data-action="focus-tags">Bulk tag</button>
          </div>
        </div>
        <table class="results-table" aria-label="Synthetic video library results">
          <thead>
            <tr>
              <th class="check-col"><input type="checkbox" data-action="select-all" aria-label="Select all results" ${results.length && results.every((item) => state.selected.has(item.id)) ? "checked" : ""}></th>
              <th class="preview-col">Preview</th>
              <th>Video</th>
              <th class="tags-col">Tags</th>
              <th class="status-col">Location</th>
            </tr>
          </thead>
          <tbody>
            ${results.map((item) => `
              <tr class="${state.selected.has(item.id) ? "is-selected" : ""}" data-action="select-video" data-id="${item.id}">
                <td class="check-col">
                  <input type="checkbox" aria-label="Select ${escapeHtml(item.name)}" ${state.selected.has(item.id) ? "checked" : ""}>
                </td>
                <td class="preview-col"><div class="thumb table-thumb ${item.scene}"></div></td>
                <td>
                  <span class="file-name">${escapeHtml(item.name)}</span>
                  <span class="file-meta">${escapeHtml(item.category)} · ${item.duration} · ${item.date}</span>
                </td>
                <td><div class="table-tags">${tagMarkup(item, 2)}</div></td>
                <td>${availabilityMarkup(item)}</td>
              </tr>`).join("") || `<tr><td colspan="5"><div class="empty-results">No synthetic videos match.</div></td></tr>`}
          </tbody>
        </table>
        ${statusMarkup()}
      </div>
      <aside class="workspace-inspector">
        <div class="inspector-titlebar">
          <h2>Video inspector</h2>
          <span class="status-chip">${video.duration}</span>
        </div>
        ${playerMarkup(video)}
        <div class="inspector-details">
          <h3>${escapeHtml(video.name)}</h3>
          <div class="detail-grid">
            <div><span>Category</span><strong>${escapeHtml(video.category)}</strong></div>
            <div><span>Status</span>${availabilityMarkup(video)}</div>
            <div><span>Added</span><strong>${video.date}</strong></div>
            <div><span>Selection</span><strong>${state.selected.has(video.id) ? "Included" : "Not selected"}</strong></div>
          </div>
        </div>
        <div class="inspector-tag-box">
          <h3>Quick tagging</h3>
          <div class="tag-list">${tagMarkup(video, 99)}</div>
          ${quickTagMarkup()}
        </div>
        <div class="workspace-actions">
          <button class="button compact" data-action="add-to-playlist">Add to playlist</button>
          <button class="button compact" data-action="relink">Relink video</button>
        </div>
      </aside>
    </section>`;
}

function renderEditorial() {
  const results = filteredVideos();
  const video = activeVideo();
  const categories = ["All categories", ...new Set(videos.map((item) => item.category))];
  preview.innerHTML = `
    <section class="editorial-shell" aria-label="Curator's desk editorial layout">
      <nav class="editorial-nav" aria-label="Curator navigation">
        <span class="editorial-brand">ReelTag</span>
        <div class="editorial-nav-links">
          <button data-action="clear">Library</button>
          <button data-action="focus-tags">Tag desk</button>
          <button data-action="add-folder">Add folder</button>
          <button data-action="play-all">Playback queue</button>
          <button data-action="relink">Relink</button>
        </div>
        <button class="button primary compact" data-action="add">+ Add to library</button>
      </nav>
      <header class="editorial-intro">
        <h1>Your footage, given a point of view.</h1>
        <p>Find the moments worth returning to. Gather them, name them, and let the next edit begin.</p>
      </header>
      <div class="editorial-search">
        ${searchField()}
        <button class="button ghost" data-action="clear">Clear search</button>
        <button class="button primary" data-action="search">Find videos</button>
      </div>
      <div class="category-ribbon" aria-label="Video categories">
        ${categories.map((category) => `
          <button class="category-button ${category === state.category ? "is-active" : ""}" data-category="${escapeHtml(category)}">
            ${escapeHtml(category)}
          </button>`).join("")}
      </div>
      <div class="editorial-grid">
        <div class="editorial-feature">
          <button class="feature-frame editorial-frame thumb ${video.scene}" data-action="select-video" data-id="${video.id}">
            <span class="play-glyph" aria-hidden="true"></span>
            <span class="feature-copy">
              <span class="feature-kicker">${escapeHtml(video.category)} · ${video.duration}</span>
              <h2>${escapeHtml(video.name.replaceAll("_", " "))}</h2>
              <p>${escapeHtml(video.tags.join(" · "))}</p>
            </span>
          </button>
          <div class="editorial-annotation">
            <strong>Editor's note</strong>
            <p>${escapeHtml(video.note)} Synthetic sample footage; no personal media or metadata is used in this preview.</p>
          </div>
          <div class="editorial-player">
            <div>
              <span class="muted" style="font-size:9px;text-transform:uppercase;letter-spacing:.08em">Media player</span>
              <strong>${escapeHtml(video.name)}</strong>
            </div>
            <button class="button compact" data-action="toggle-play">${state.playing ? "Pause" : "Play"}</button>
            <div class="scrubber" aria-label="Preview timeline"><span></span></div>
            <span class="muted" style="font-size:10px">${state.playing ? "01:37" : "00:00"} / ${video.duration}</span>
          </div>
        </div>
        <aside>
          <div class="section-heading">
            <h2>On the curation desk</h2>
            <span class="muted" style="font-size:10px">${state.selected.size} selected</span>
          </div>
          <div class="curated-list">
            ${results.map((item) => `
              <button class="curated-item ${item.id === video.id ? "is-selected" : ""}" data-action="select-video" data-id="${item.id}">
                <span class="thumb ${item.scene}"></span>
                <span>
                  <span class="curated-title">${escapeHtml(item.name.replaceAll("_", " "))}</span>
                  <span class="curated-meta">${escapeHtml(item.category)} · ${item.duration} · ${escapeHtml(item.tags[0])}</span>
                </span>
                <span class="curated-select">${state.selected.has(item.id) ? "✓" : "+"}</span>
              </button>`).join("") || `<div class="empty-results">No entries for this shelf.</div>`}
          </div>
          <div class="curation-panel">
            <h2>Shape the selection</h2>
            <p>Quick tags apply to selected videos. The active video remains in view while you curate.</p>
            ${quickTagMarkup()}
            <div class="curation-actions">
              <button class="button compact ghost" data-action="select-all">Select all</button>
              <button class="button compact ghost" data-action="clear-selection">Clear selection</button>
              <button class="button compact" data-action="play-all">Play selection</button>
              <button class="button compact" data-action="relink">Relink missing</button>
            </div>
          </div>
        </aside>
      </div>
      ${statusMarkup()}
    </section>`;
}

function render({ animate = true } = {}) {
  if (state.layout === "screening") renderScreening();
  if (state.layout === "workspace") renderWorkspace();
  if (state.layout === "editorial") renderEditorial();
  if (animate) {
    preview.classList.remove("is-entering");
    requestAnimationFrame(() => preview.classList.add("is-entering"));
  }
}

function notify(message) {
  state.status = message;
  toast.textContent = message;
  toast.classList.add("is-visible");
  clearTimeout(notify.timeout);
  notify.timeout = setTimeout(() => toast.classList.remove("is-visible"), 2400);
}

function setLayout(layout) {
  state.layout = layout;
  document.querySelectorAll(".concept-button").forEach((button) => {
    const active = button.dataset.layout === layout;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  render();
  requestAnimationFrame(() => {
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
    preview.focus({ preventScroll: true });
  });
}

function toggleTheme() {
  state.theme = state.theme === "cinema" ? "electric" : "cinema";
  document.body.dataset.theme = state.theme;
  const button = document.querySelector("#theme-toggle");
  button.setAttribute("aria-label", state.theme === "cinema" ? "Switch to electric dark theme" : "Switch to cinema dark theme");
  notify(`Theme switched to ${state.theme === "cinema" ? "Cinema dark" : "Electric dark"}.`);
  render({ animate: false });
}

function selectedVideos() {
  return videos.filter((video) => state.selected.has(video.id));
}

function applyTags(rawTags) {
  const tags = rawTags.split(",").map((tag) => tag.trim()).filter(Boolean);
  if (!tags.length) {
    notify("Enter one or more tags before applying them.");
    return;
  }
  const selected = selectedVideos();
  if (!selected.length) {
    notify("Select at least one video first.");
    return;
  }
  selected.forEach((video) => {
    video.tags = [...new Set([...video.tags, ...tags])];
  });
  notify(`Added ${tags.length} tag${tags.length === 1 ? "" : "s"} to ${selected.length} video${selected.length === 1 ? "" : "s"}.`);
  render({ animate: false });
}

function removeTags(rawTags) {
  const tags = rawTags.split(",").map((tag) => tag.trim().toLowerCase()).filter(Boolean);
  const selected = selectedVideos();
  if (!tags.length || !selected.length) {
    notify(tags.length ? "Select at least one video first." : "Enter the tags to remove first.");
    return;
  }
  selected.forEach((video) => {
    video.tags = video.tags.filter((tag) => !tags.includes(tag.toLowerCase()));
  });
  notify(`Removed matching tags from ${selected.length} video${selected.length === 1 ? "" : "s"}.`);
  render({ animate: false });
}

function addVideo() {
  state.addedCount += 1;
  const id = videos.length + 1;
  videos.push({
    id,
    name: `Synthetic_Import_${String(state.addedCount).padStart(2, "0")}.mp4`,
    category: "Cinema",
    duration: "00:42",
    date: "Preview import",
    tags: ["synthetic", "new"],
    status: "Available",
    scene: ["studio", "neon", "market"][state.addedCount % 3],
    note: "A synthetic import demonstrating the add-video workflow.",
  });
  state.activeId = id;
  state.selected = new Set([id]);
  notify("Added one synthetic preview clip. No files were read or copied.");
  render({ animate: false });
}

function relinkVideos() {
  const missing = videos.filter((video) => video.status !== "Available");
  if (!missing.length) {
    notify("All synthetic locations are available.");
    return;
  }
  missing.forEach((video) => { video.status = "Available"; });
  notify(`Relinked ${missing.length} synthetic location${missing.length === 1 ? "" : "s"}.`);
  render({ animate: false });
}

document.querySelector(".concept-switcher").addEventListener("click", (event) => {
  const button = event.target.closest("[data-layout]");
  if (button) setLayout(button.dataset.layout);
});

document.querySelector("#theme-toggle").addEventListener("click", toggleTheme);

preview.addEventListener("click", (event) => {
  const categoryButton = event.target.closest("[data-category]");
  if (categoryButton) {
    state.category = categoryButton.dataset.category;
    notify(`Category changed to ${state.category}.`);
    render({ animate: false });
    return;
  }

  const target = event.target.closest("[data-action]");
  if (!target) return;
  const action = target.dataset.action;

  if (action === "select-video") {
    const id = Number(target.dataset.id);
    state.activeId = id;
    if (state.selected.has(id)) state.selected.delete(id);
    else state.selected.add(id);
    notify(`${state.selected.has(id) ? "Selected" : "Deselected"} ${activeVideo().name}.`);
    render({ animate: false });
  } else if (action === "search") {
    notify(`Found ${filteredVideos().length} synthetic video${filteredVideos().length === 1 ? "" : "s"}.`);
    render({ animate: false });
  } else if (action === "clear") {
    state.query = "";
    state.category = "All categories";
    notify("Search and category filters cleared.");
    render({ animate: false });
  } else if (action === "add") {
    addVideo();
  } else if (action === "add-folder") {
    notify("Folder scan preview: 3 synthetic videos would be checked before import.");
  } else if (action === "toggle-theme") {
    toggleTheme();
  } else if (action === "toggle-play") {
    state.playing = !state.playing;
    notify(`${state.playing ? "Playing" : "Paused"} the preview state for ${activeVideo().name}.`);
    render({ animate: false });
  } else if (action === "play-all") {
    const count = state.selected.size || filteredVideos().length;
    state.playing = true;
    notify(`Playback preview queued for ${count} synthetic video${count === 1 ? "" : "s"}.`);
    render({ animate: false });
  } else if (action === "add-to-playlist") {
    notify(`Added ${activeVideo().name} to the preview playlist.`);
  } else if (action === "select-all") {
    filteredVideos().forEach((video) => state.selected.add(video.id));
    notify(`Selected ${filteredVideos().length} visible videos.`);
    render({ animate: false });
  } else if (action === "clear-selection") {
    state.selected.clear();
    notify("Selection cleared.");
    render({ animate: false });
  } else if (action === "focus-tags") {
    preview.querySelector(".tag-input")?.focus();
    notify("Quick tag entry focused.");
  } else if (action === "remove-tags") {
    removeTags(preview.querySelector(".tag-input")?.value || "");
  } else if (action === "relink") {
    relinkVideos();
  }
});

preview.addEventListener("input", (event) => {
  if (event.target.matches(".search-input")) state.query = event.target.value;
});

preview.addEventListener("change", (event) => {
  if (event.target.matches(".category-select")) {
    state.category = event.target.value;
    notify(`Category changed to ${state.category}.`);
    render({ animate: false });
  }
});

preview.addEventListener("submit", (event) => {
  if (!event.target.matches('[data-form="tag"]')) return;
  event.preventDefault();
  applyTags(event.target.querySelector(".tag-input")?.value || "");
});

preview.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && event.target.matches(".search-input")) {
    event.preventDefault();
    notify(`Found ${filteredVideos().length} synthetic video${filteredVideos().length === 1 ? "" : "s"}.`);
    render({ animate: false });
  }
});

document.addEventListener("keydown", (event) => {
  if (event.altKey && ["1", "2", "3"].includes(event.key)) {
    setLayout(["screening", "workspace", "editorial"][Number(event.key) - 1]);
  }
});

if ("scrollRestoration" in history) history.scrollRestoration = "manual";
render({ animate: false });
requestAnimationFrame(() => window.scrollTo(0, 0));
