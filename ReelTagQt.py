#!/usr/bin/env python3
"""Optional PySide6 frontend for Reeltag."""

from __future__ import annotations

import random
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import reeltag_core as ReelTag


def main() -> None:
    try:
        from PySide6 import QtCore, QtGui, QtWidgets
    except ImportError as error:
        raise SystemExit(
            "PySide6 is required for the Qt frontend. Install it into this "
            f"Python environment with: {sys.executable} -m pip install "
            "PySide6-Essentials"
        ) from error

    class TaskSignals(QtCore.QObject):
        finished = QtCore.Signal(object)
        failed = QtCore.Signal(str)

    class BackgroundTask(QtCore.QRunnable):
        def __init__(
            self,
            operation: Callable[..., object],
            *args: object,
        ) -> None:
            super().__init__()
            self.operation = operation
            self.args = args
            self.signals = TaskSignals()
            self.setAutoDelete(False)

        @QtCore.Slot()
        def run(self) -> None:
            try:
                result = self.operation(*self.args)
            except (
                OSError,
                RuntimeError,
                sqlite3.Error,
                ValueError,
                subprocess.SubprocessError,
            ) as error:
                self.signals.failed.emit(str(error))
                return
            self.signals.finished.emit(result)

    class ReeltagWindow(QtWidgets.QMainWindow):
        refresh_requested = QtCore.Signal()

        def __init__(
            self,
            db_path: Path = ReelTag.DB_PATH,
            start_bridge: bool = True,
        ) -> None:
            super().__init__()
            self.db_path = Path(db_path)
            self.current_video: str | None = None
            self.imported_paths: list[str] = []
            self.player_by_label: dict[str, tuple[str, ...] | None] = {
                "System default": None
            }
            self.player_by_label.update(ReelTag.available_media_players())
            self._vlc_http_password: str | None = None
            self.bridge: ReelTag.LiveTagBridge | None = None
            self.task_pool = QtCore.QThreadPool.globalInstance()
            self.dark_mode = False
            self.font_size = ReelTag.DEFAULT_FONT_SIZE_PT
            self.tasks: list[BackgroundTask] = []
            self.refresh_requested.connect(self.refresh)
            self._build_ui()
            self._apply_theme()
            self.refresh()
            if start_bridge:
                self.start_live_tag_bridge()

        def _build_ui(self) -> None:
            self.setWindowTitle("Reeltag")
            self.resize(*ReelTag.MAIN_WINDOW_SIZE)
            central = QtWidgets.QWidget()
            self.setCentralWidget(central)
            shell = QtWidgets.QHBoxLayout(central)
            shell.setContentsMargins(0, 0, 0, 0)
            shell.setSpacing(0)

            sidebar = QtWidgets.QFrame()
            sidebar.setObjectName("sidebar")
            sidebar.setFixedWidth(350)
            sidebar_layout = QtWidgets.QVBoxLayout(sidebar)
            sidebar_layout.setContentsMargins(16, 24, 16, 16)
            brand = QtWidgets.QLabel("RT  Reeltag")
            brand.setObjectName("brand")
            sidebar_layout.addWidget(brand)
            sidebar_layout.addSpacing(16)
            for label, action in (
                ("Library", self.clear_search),
                ("Add videos", self.add_videos),
                ("Tags", lambda: self.tag_entry.setFocus()),
                ("Play all", self.play_results),
                ("Relink videos", self.relink_videos),
            ):
                button = QtWidgets.QPushButton(label)
                button.setProperty("navigation", True)
                button.clicked.connect(action)
                sidebar_layout.addWidget(button)
            sidebar_layout.addStretch()
            self.library_label = QtWidgets.QLabel("Library: 0 videos")
            self.library_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.library_label.setObjectName("libraryCount")
            sidebar_layout.addWidget(self.library_label)
            shell.addWidget(sidebar)

            main = QtWidgets.QWidget()
            main_layout = QtWidgets.QVBoxLayout(main)
            main_layout.setContentsMargins(28, 24, 28, 18)
            main_layout.setSpacing(12)
            header = QtWidgets.QHBoxLayout()
            heading = QtWidgets.QVBoxLayout()
            title = QtWidgets.QLabel("Your video library")
            title.setObjectName("pageTitle")
            subtitle = QtWidgets.QLabel(
                "Search, organize, and play your tagged videos."
            )
            subtitle.setObjectName("muted")
            heading.addWidget(title)
            heading.addWidget(subtitle)
            header.addLayout(heading, 1)
            add_button = QtWidgets.QPushButton("+ Add videos")
            add_button.setProperty("primary", True)
            add_button.clicked.connect(self.add_videos)
            header.addWidget(add_button)
            main_layout.addLayout(header)

            search_card = self._card()
            search_layout = QtWidgets.QGridLayout(search_card)
            search_heading = QtWidgets.QLabel("Find videos")
            search_heading.setObjectName("sectionTitle")
            search_layout.addWidget(search_heading, 0, 0, 1, 4)
            self.category_picker = QtWidgets.QComboBox()
            self.category_picker.addItem("All categories")
            self.category_picker.currentTextChanged.connect(self.refresh)
            self.search_entry = QtWidgets.QLineEdit()
            self.search_entry.setPlaceholderText("Search tags")
            self.search_entry.returnPressed.connect(self.search)
            search_button = QtWidgets.QPushButton("Search")
            search_button.setProperty("primary", True)
            search_button.clicked.connect(self.search)
            clear_button = QtWidgets.QPushButton("Clear")
            clear_button.clicked.connect(self.clear_search)
            search_layout.addWidget(QtWidgets.QLabel("Category"), 1, 0)
            search_layout.addWidget(self.category_picker, 1, 1)
            search_layout.addWidget(self.search_entry, 1, 2)
            search_layout.addWidget(search_button, 1, 3)
            search_layout.addWidget(clear_button, 1, 4)
            search_layout.setColumnStretch(2, 1)
            help_text = QtWidgets.QLabel(
                "Separate tags with commas for any match; use AND to require all tags."
            )
            help_text.setObjectName("muted")
            search_layout.addWidget(help_text, 2, 0, 1, 5)
            main_layout.addWidget(search_card)

            actions = QtWidgets.QHBoxLayout()
            for label, action in (
                ("Shuffle", self.shuffle_results),
                ("Play all", self.play_results),
                ("Add to playlist", self.add_results_to_playlist),
                ("Clear selection", self.clear_selection),
                ("Remove from library", self.remove_selected_from_library),
            ):
                button = QtWidgets.QPushButton(label)
                button.clicked.connect(action)
                actions.addWidget(button)
            actions.addStretch()
            main_layout.addLayout(actions)

            player_row = QtWidgets.QHBoxLayout()
            player_row.addWidget(QtWidgets.QLabel("Media player:"))
            self.player_picker = QtWidgets.QComboBox()
            self.player_picker.addItems(list(self.player_by_label))
            player_row.addWidget(self.player_picker)
            choose_player = QtWidgets.QPushButton("Choose other...")
            choose_player.clicked.connect(self.choose_player)
            player_row.addWidget(choose_player)
            player_row.addStretch()
            main_layout.addLayout(player_row)

            tagging_card = self._card()
            tagging_layout = QtWidgets.QVBoxLayout(tagging_card)
            tagging_header = QtWidgets.QHBoxLayout()
            tagging_heading = QtWidgets.QLabel("Quick tagging")
            tagging_heading.setObjectName("sectionTitle")
            tagging_header.addWidget(tagging_heading)
            self.selection_badge = QtWidgets.QLabel("No selection")
            self.selection_badge.setObjectName("warningBadge")
            tagging_header.addStretch()
            tagging_header.addWidget(self.selection_badge)
            tagging_layout.addLayout(tagging_header)
            self.current_video_label = QtWidgets.QLabel("Current video: none")
            self.current_video_label.setObjectName("muted")
            tagging_layout.addWidget(self.current_video_label)
            tag_actions = QtWidgets.QHBoxLayout()
            self.tag_entry = QtWidgets.QLineEdit()
            self.tag_entry.setPlaceholderText("Enter comma-separated tags")
            self.tag_entry.returnPressed.connect(self.add_tags_to_selected)
            tag_actions.addWidget(self.tag_entry, 1)
            self.tag_action_button = QtWidgets.QPushButton("Tag actions")
            tag_menu = QtWidgets.QMenu(self.tag_action_button)
            tag_menu.addAction("Add tags", self.add_tags_to_selected)
            tag_menu.addAction("Remove tags", self.remove_tags_from_selected)
            tag_menu.addAction("Edit video tags", self.edit_video_tags)
            self.tag_action_button.setMenu(tag_menu)
            tag_actions.addWidget(self.tag_action_button)
            tagging_layout.addLayout(tag_actions)
            main_layout.addWidget(tagging_card)

            results_card = self._card()
            results_layout = QtWidgets.QVBoxLayout(results_card)
            results_header = QtWidgets.QHBoxLayout()
            results_heading = QtWidgets.QLabel("Search results")
            results_heading.setObjectName("sectionTitle")
            results_header.addWidget(results_heading)
            results_header.addStretch()
            self.results_summary = QtWidgets.QLabel("Results: 0 videos")
            self.results_summary.setObjectName("muted")
            results_header.addWidget(self.results_summary)
            results_layout.addLayout(results_header)
            self.results = QtWidgets.QTableWidget(0, 4)
            self.results.setHorizontalHeaderLabels(
                ["Preview", "Video", "Tags", "Location status"]
            )
            self.results.setSelectionBehavior(
                QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows
            )
            self.results.setSelectionMode(
                QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection
            )
            self.results.setEditTriggers(
                QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
            )
            self.results.setContextMenuPolicy(
                QtCore.Qt.ContextMenuPolicy.CustomContextMenu
            )
            self.results.customContextMenuRequested.connect(
                self.show_results_menu
            )
            self.results.itemSelectionChanged.connect(self.on_selection_changed)
            self.results.itemDoubleClicked.connect(
                lambda _item: self.play_selected()
            )
            self.results.verticalHeader().setVisible(False)
            self.results.setAlternatingRowColors(True)
            self.results.setIconSize(QtCore.QSize(96, 54))
            header_view = self.results.horizontalHeader()
            header_view.setSectionResizeMode(
                0, QtWidgets.QHeaderView.ResizeMode.Fixed
            )
            header_view.resizeSection(0, 150)
            header_view.setSectionResizeMode(
                1, QtWidgets.QHeaderView.ResizeMode.Stretch
            )
            header_view.setSectionResizeMode(
                2, QtWidgets.QHeaderView.ResizeMode.Fixed
            )
            header_view.resizeSection(2, 220)
            header_view.setSectionResizeMode(
                3, QtWidgets.QHeaderView.ResizeMode.Fixed
            )
            header_view.resizeSection(3, 250)
            results_layout.addWidget(self.results, 1)
            main_layout.addWidget(results_card, 1)

            footer = QtWidgets.QHBoxLayout()
            self.status_label = QtWidgets.QLabel("Ready.")
            self.status_label.setObjectName("muted")
            footer.addWidget(self.status_label, 1)
            self.bridge_label = QtWidgets.QLabel("Bridge offline")
            self.bridge_label.setObjectName("warningBadge")
            footer.addWidget(self.bridge_label)
            footer.addWidget(QtWidgets.QLabel("Font size:"))
            self.font_size_spin = QtWidgets.QSpinBox()
            self.font_size_spin.setRange(
                ReelTag.MIN_FONT_SIZE_PT, ReelTag.MAX_FONT_SIZE_PT
            )
            self.font_size_spin.setValue(self.font_size)
            self.font_size_spin.setSuffix(" pt")
            self.font_size_spin.setFixedWidth(82)
            self.font_size_spin.setToolTip(
                "Adjust and save the application font size."
            )
            self.font_size_spin.setAccessibleName("Font size")
            self.font_size_spin.valueChanged.connect(self.change_font_size)
            footer.addWidget(self.font_size_spin)
            self.dark_mode_check = QtWidgets.QCheckBox("Dark mode")
            self.dark_mode_check.toggled.connect(self.toggle_dark_mode)
            footer.addWidget(self.dark_mode_check)
            main_layout.addLayout(footer)
            main_scroller = QtWidgets.QScrollArea()
            main_scroller.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            main_scroller.setWidgetResizable(True)
            main_scroller.setWidget(main)
            shell.addWidget(main_scroller, 1)

            self.statusBar().hide()
            try:
                self.dark_mode = ReelTag.load_dark_mode_preference()
                self.dark_mode_check.setChecked(self.dark_mode)
            except RuntimeError as error:
                self.status_label.setText(str(error))
            try:
                self.font_size = ReelTag.load_font_size_preference()
                self.font_size_spin.blockSignals(True)
                self.font_size_spin.setValue(self.font_size)
                self.font_size_spin.blockSignals(False)
            except RuntimeError as error:
                self.status_label.setText(str(error))

        def _card(self) -> QtWidgets.QFrame:
            card = QtWidgets.QFrame()
            card.setObjectName("card")
            card.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
            return card

        def _apply_theme(self) -> None:
            if self.dark_mode:
                colors = {
                    "background": "#000510",
                    "surface": "#1F1F2E",
                    "active": "#263A4E",
                    "field": "#0A0A0A",
                    "sidebar": "#1F1F2E",
                    "panel": "#0A0A0A",
                    "card": "#1F1F2E",
                    "primary": "#00FFFF",
                    "primary_hover": "#59FFFF",
                    "secondary": "#00FFFF",
                    "text": "#ADD8E6",
                    "text_muted": "#ADD8E6",
                    "accent": "#00FFFF",
                    "accent_hover": "#59FFFF",
                    "selection": "#00BFFF",
                    "border": "#31516B",
                    "success": "#2EBD85",
                    "warning": "#FF69B4",
                    "error": "#D64545",
                    "warning_surface": "#301526",
                    "primary_text": "#000510",
                }
            else:
                colors = {
                    "background": "#0B0B0C",
                    "sidebar": "#131417",
                    "panel": "#1A1D21",
                    "card": "#23272F",
                    "primary": "#C22E2E",
                    "primary_hover": "#D53A3A",
                    "secondary": "#E2B44B",
                    "accent": "#4EA8DE",
                    "text": "#F0F0F0",
                    "text_muted": "#8C919C",
                    "success": "#2EBD85",
                    "warning": "#F2B134",
                    "error": "#D64545",
                    "border": "#2D3138",
                    "selection": "#263445",
                    "primary_text": "#F0F0F0",
                }
            self.setStyleSheet(
                f"""
                QMainWindow, QWidget {{
                    background: {colors["background"]};
                    color: {colors["text"]};
                    font-size: {self.font_size}pt;
                }}
                QFrame#sidebar, QFrame#sidebar QWidget {{
                    background: {colors["sidebar"]};
                }}
                QFrame#card {{
                    background: {colors["card"]};
                    border: 1px solid {colors["border"]};
                    border-radius: 5px;
                    padding: 16px;
                }}
                QFrame#card QWidget {{
                    background: {colors["card"]};
                }}
                QLabel#pageTitle {{
                    font-size: {self.font_size + 10}pt;
                    font-weight: 700;
                }}
                QLabel#brand {{
                    color: {colors["secondary"]};
                    font-size: {self.font_size + 7}pt;
                    font-weight: 700;
                }}
                QLabel#sectionTitle {{
                    font-size: {self.font_size - 1}pt;
                    font-weight: 700;
                }}
                QLabel#muted {{
                    color: {colors["text_muted"]};
                }}
                QLabel#libraryCount {{
                    background: {colors["panel"]};
                    color: {colors["secondary"]};
                    padding: 6px 10px;
                    border-radius: 4px;
                    font-weight: 600;
                }}
                QLabel#warningBadge {{
                    background: {colors["panel"]};
                    color: {colors["warning"]};
                    padding: 6px 10px;
                    border-radius: 4px;
                    font-weight: 600;
                }}
                QPushButton {{
                    background: {colors["panel"]};
                    border: 1px solid {colors["border"]};
                    color: {colors["text"]};
                    padding: 10px 14px;
                    border-radius: 3px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    border-color: {colors["accent"]};
                }}
                QPushButton[navigation="true"] {{
                    background: transparent;
                    border-color: transparent;
                    text-align: left;
                }}
                QPushButton[navigation="true"]:hover {{
                    background: {colors["selection"]};
                    border-color: {colors["border"]};
                }}
                QPushButton[primary="true"] {{
                    background: {colors["primary"]};
                    color: {colors["primary_text"]};
                    border-color: {colors["primary"]};
                }}
                QPushButton[primary="true"]:hover {{
                    background: {colors["primary_hover"]};
                }}
                QLineEdit, QComboBox, QTableWidget {{
                    background: {colors["panel"]};
                    border: 1px solid {colors["border"]};
                    padding: 10px;
                    selection-background-color: {colors["selection"]};
                    selection-color: {colors["text"]};
                }}
                QHeaderView::section {{
                    background: {colors["panel"]};
                    color: {colors["text"]};
                    border: 1px solid {colors["border"]};
                    padding: 10px;
                }}
                QTableWidget {{
                    alternate-background-color: {colors["card"]};
                    gridline-color: {colors["border"]};
                }}
                QMenu {{
                    background: {colors["panel"]};
                    border: 1px solid {colors["border"]};
                }}
                QMenu::item:selected {{
                    background: {colors["selection"]};
                }}
                """
            )

        def toggle_dark_mode(self, enabled: bool) -> None:
            self.dark_mode = enabled
            self._apply_theme()
            try:
                ReelTag.save_dark_mode_preference(enabled)
                self.status_label.setText("Appearance preference saved.")
            except RuntimeError as error:
                self._show_error("Appearance preference not saved", str(error))

        def change_font_size(self, font_size: int) -> None:
            self.font_size = font_size
            self._apply_theme()
            try:
                ReelTag.save_font_size_preference(font_size)
                self.status_label.setText("Font size saved.")
            except RuntimeError as error:
                self._show_error("Font size preference not saved", str(error))

        def _run_task(
            self,
            operation: Callable[..., object],
            *args: object,
            finished: Callable[[object], None],
            failed: Callable[[str], None] | None = None,
        ) -> None:
            task = BackgroundTask(operation, *args)
            def completed(result: object) -> None:
                self._task_finished(task)
                finished(result)

            def failed_operation(message: str) -> None:
                self._task_finished(task)
                if failed is None:
                    self._show_error("Operation failed", message)
                else:
                    failed(message)

            task.signals.finished.connect(completed)
            task.signals.failed.connect(
                failed_operation
            )
            self.tasks.append(task)
            self.task_pool.start(task)

        def _task_finished(self, task: BackgroundTask) -> None:
            if task in self.tasks:
                self.tasks.remove(task)

        def refresh(self, *_args: object) -> None:
            try:
                ReelTag.initialize_database(self.db_path)
                count = ReelTag.get_library_video_count(self.db_path)
                categories = ReelTag.get_video_categories(self.db_path)
                selected_category = (
                    self.category_picker.currentText()
                    if hasattr(self, "category_picker")
                    else "All categories"
                )
                self.category_picker.blockSignals(True)
                self.category_picker.clear()
                self.category_picker.addItems(["All categories", *categories])
                index = self.category_picker.findText(selected_category)
                self.category_picker.setCurrentIndex(max(index, 0))
                self.category_picker.blockSignals(False)
                self.library_label.setText(
                    f"Library: {count} video{'' if count == 1 else 's'}"
                )
                query = self.search_entry.text().strip()
                category = self._selected_category()
                if query or category:
                    self._display_videos(
                        ReelTag.search_videos(self.db_path, query, category)
                    )
                elif self.imported_paths:
                    self._display_videos(
                        ReelTag.get_videos_by_paths(
                            self.db_path, self.imported_paths
                        )
                    )
            except (OSError, sqlite3.Error, RuntimeError) as error:
                self._show_error("Video library unavailable", str(error))

        def search(self) -> None:
            category = self._selected_category()
            query = self.search_entry.text().strip()
            if not query and not category:
                self._show_info(
                    "Search for videos",
                    "Enter tags or choose a category before searching.",
                )
                return
            try:
                self._display_videos(
                    ReelTag.search_videos(self.db_path, query, category)
                )
                self.status_label.setText(
                    f"Found {self.results.rowCount()} video(s)."
                )
            except (OSError, sqlite3.Error, RuntimeError) as error:
                self._show_error("Search failed", str(error))

        def clear_search(self) -> None:
            self.search_entry.clear()
            self.category_picker.setCurrentIndex(0)
            self.imported_paths = []
            self._display_videos([])
            self.refresh()
            self.status_label.setText("Ready.")

        def _selected_category(self) -> str:
            value = self.category_picker.currentText().strip()
            return "" if value.casefold() == "all categories" else value

        def _display_videos(self, videos: list[tuple[str, str]]) -> None:
            self.results.clearContents()
            self.results.setRowCount(len(videos))
            for row, (path, tags) in enumerate(videos):
                preview = QtWidgets.QTableWidgetItem("Loading...")
                preview.setData(QtCore.Qt.ItemDataRole.UserRole, path)
                video_item = QtWidgets.QTableWidgetItem(Path(path).name)
                video_item.setToolTip(path)
                tags_item = QtWidgets.QTableWidgetItem(tags)
                location = "Available" if Path(path).is_file() else "Missing"
                location_item = QtWidgets.QTableWidgetItem(location)
                if location == "Missing":
                    location_item.setForeground(QtGui.QColor("#FF69B4"))
                self.results.setItem(row, 0, preview)
                self.results.setItem(row, 1, video_item)
                self.results.setItem(row, 2, tags_item)
                self.results.setItem(row, 3, location_item)
                if location == "Available":
                    self._load_thumbnail(path)
            self.results_summary.setText(
                f"Results: {len(videos)} video{'' if len(videos) == 1 else 's'}"
            )
            self.on_selection_changed()

        def _load_thumbnail(self, path: str) -> None:
            def complete(result: object) -> None:
                data = bytes(result)
                image = QtGui.QPixmap()
                image.loadFromData(data)
                for row in range(self.results.rowCount()):
                    item = self.results.item(row, 0)
                    if item and item.data(QtCore.Qt.ItemDataRole.UserRole) == path:
                        item.setText("")
                        item.setIcon(
                            QtGui.QIcon(
                                image.scaled(
                                    96,
                                    54,
                                    QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                    QtCore.Qt.TransformationMode.SmoothTransformation,
                                )
                            )
                        )
                        break

            self._run_task(
                ReelTag.generate_video_thumbnail,
                path,
                finished=complete,
                failed=lambda _message: self._thumbnail_unavailable(path),
            )

        def _thumbnail_unavailable(self, path: str) -> None:
            for row in range(self.results.rowCount()):
                item = self.results.item(row, 0)
                if item and item.data(QtCore.Qt.ItemDataRole.UserRole) == path:
                    item.setText("Unavailable")
                    break

        def on_selection_changed(self) -> None:
            paths = self.selected_paths()
            if not paths:
                self.selection_badge.setText("No selection")
                self.current_video = None
                self.current_video_label.setText("Current video: none")
                return
            self.selection_badge.setText(
                f"{len(paths)} selected" if len(paths) > 1 else "1 selected"
            )
            self.current_video = paths[0]
            self.current_video_label.setText(
                f"Current video: {Path(paths[0]).name}"
            )

        def selected_paths(self) -> list[str]:
            paths = []
            for row in sorted(
                {index.row() for index in self.results.selectedIndexes()}
            ):
                item = self.results.item(row, 0)
                path = item.data(QtCore.Qt.ItemDataRole.UserRole) if item else None
                if isinstance(path, str):
                    paths.append(path)
            return paths

        def clear_selection(self) -> None:
            self.results.clearSelection()

        def add_videos(self) -> None:
            paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
                self,
                "Choose videos to add to your library",
                str(Path.home()),
                "Videos (*.mp4 *.mov *.mkv *.MP4 *.MOV *.MKV)",
            )
            if not paths:
                return
            self.status_label.setText(
                f"Adding {len(paths)} video(s). Hashing files may take a while..."
            )
            QtWidgets.QApplication.setOverrideCursor(
                QtCore.Qt.CursorShape.WaitCursor
            )
            self._run_task(
                ReelTag.register_videos,
                self.db_path,
                paths,
                finished=self._videos_added,
                failed=self._video_add_failed,
            )

        def _videos_added(self, result: object) -> None:
            QtWidgets.QApplication.restoreOverrideCursor()
            paths = list(result)
            self.imported_paths = paths
            self.search_entry.clear()
            self.category_picker.setCurrentIndex(0)
            self.refresh()
            self.results.clearSelection()
            for row in range(self.results.rowCount()):
                item = self.results.item(row, 0)
                if item and item.data(QtCore.Qt.ItemDataRole.UserRole) in paths:
                    self.results.item(row, 0).setSelected(True)
                    self.results.item(row, 1).setSelected(True)
                    self.results.item(row, 2).setSelected(True)
                    self.results.item(row, 3).setSelected(True)
            self.status_label.setText(f"Added and selected {len(paths)} video(s).")

        def _video_add_failed(self, message: str) -> None:
            QtWidgets.QApplication.restoreOverrideCursor()
            self._show_error("Could not add videos", message)

        def _entered_tags(self) -> list[str] | None:
            tags = [
                tag.strip()
                for tag in self.tag_entry.text().split(",")
                if tag.strip()
            ]
            if not tags:
                self._show_info(
                    "No tags entered",
                    "Enter one or more comma-separated tags.",
                )
                return None
            return tags

        def add_tags_to_selected(self) -> None:
            paths = self.selected_paths()
            tags = self._entered_tags()
            if not paths:
                self._show_info(
                    "Select videos", "Select one or more videos from the list."
                )
                return
            if tags is None:
                return
            try:
                ReelTag.add_tags_to_videos(self.db_path, paths, tags)
                self.tag_entry.clear()
                self.refresh()
                self.status_label.setText(
                    f"Added tags to {len(paths)} video(s)."
                )
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                self._show_error("Could not save tags", str(error))

        def remove_tags_from_selected(self) -> None:
            paths = self.selected_paths()
            tags = self._entered_tags()
            if not paths:
                self._show_info(
                    "Select videos", "Select one or more videos from the list."
                )
                return
            if tags is None:
                return
            try:
                removed = ReelTag.remove_video_tags(
                    self.db_path, paths, tags
                )
                self.tag_entry.clear()
                self.refresh()
                self.status_label.setText(
                    f"Removed {removed} tag assignment(s)."
                )
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                self._show_error("Could not remove tags", str(error))

        def edit_video_tags(self) -> None:
            paths = self.selected_paths()
            if len(paths) != 1:
                self._show_info(
                    "Select a video", "Select one video to edit its tags."
                )
                return
            path = paths[0]
            try:
                existing = ReelTag.get_video_tags(self.db_path, path)
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                self._show_error("Could not load tags", str(error))
                return
            value, accepted = QtWidgets.QInputDialog.getText(
                self,
                "Edit video tags",
                "Edit comma-separated tags; leave empty to remove all tags:",
                QtWidgets.QLineEdit.EchoMode.Normal,
                ", ".join(existing),
            )
            if not accepted:
                return
            try:
                ReelTag.replace_video_tags(self.db_path, path, value.split(","))
                self.refresh()
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                self._show_error("Could not save tags", str(error))

        def shuffle_results(self) -> None:
            if self.results.rowCount() == 0:
                self._show_info(
                    "No search results",
                    "Search for videos before shuffling the results.",
                )
                return
            videos = [
                (
                    self.results.item(row, 0).data(
                        QtCore.Qt.ItemDataRole.UserRole
                    ),
                    self.results.item(row, 2).text(),
                )
                for row in range(self.results.rowCount())
            ]
            random.shuffle(videos)
            self._display_videos(videos)
            self.status_label.setText(f"Shuffled {len(videos)} video(s).")

        def remove_selected_from_library(self) -> None:
            paths = self.selected_paths()
            if not paths:
                self._show_info("Select videos", "Select videos to remove first.")
                return
            answer = QtWidgets.QMessageBox.question(
                self,
                "Remove video(s) from library",
                f"Remove {len(paths)} selected video(s) and their tags?\n\n"
                "Video files on disk will not be deleted.",
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
            )
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
            try:
                removed = ReelTag.remove_videos_from_library(
                    self.db_path, paths
                )
                self.imported_paths = [
                    path for path in self.imported_paths if path not in paths
                ]
                self.refresh()
                self.status_label.setText(
                    f"Removed {removed} video(s) from the library."
                )
            except (OSError, sqlite3.Error, RuntimeError) as error:
                self._show_error("Could not remove videos", str(error))

        def choose_player(self) -> None:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Choose a media player executable"
            )
            if not path:
                return
            if not Path(path).is_file() or not os.access(path, os.X_OK):
                self._show_error(
                    "Not an executable", "Choose an executable media player file."
                )
                return
            label = f"Custom: {Path(path).name}"
            self.player_by_label[label] = (path,)
            self.player_picker.addItem(label)
            self.player_picker.setCurrentText(label)

        def play_selected(self) -> None:
            paths = self.selected_paths()
            if not paths:
                self._show_info("Select a video", "Select a video first.")
                return
            self._play_videos(paths)

        def play_results(self) -> None:
            paths = [
                self.results.item(row, 0).data(
                    QtCore.Qt.ItemDataRole.UserRole
                )
                for row in range(self.results.rowCount())
            ]
            if not paths:
                self._show_info("No search results", "Search for videos first.")
                return
            self._play_videos(paths)

        def _play_videos(self, paths: list[str]) -> None:
            label = self.player_picker.currentText()
            command = self.player_by_label.get(label)
            try:
                if label in ReelTag.VLC_HTTP_PORTS:
                    started, port, password = self._start_vlc_interface(
                        label, paths
                    )
                    if not started:
                        ReelTag.replace_vlc_playlist(port, password, paths)
                else:
                    subprocess.Popen(
                        ReelTag.build_player_argv(command, paths),
                        start_new_session=True,
                    )
                self.status_label.setText(
                    f"Sent {len(paths)} video(s) to {label}."
                )
            except (
                OSError,
                RuntimeError,
                ValueError,
                subprocess.SubprocessError,
            ) as error:
                self._show_error("Could not start media player", str(error))

        def _start_vlc_interface(
            self, label: str, paths: list[str]
        ) -> tuple[bool, int, str]:
            port = ReelTag.VLC_HTTP_PORTS[label]
            if self._vlc_http_password is None:
                self._vlc_http_password = ReelTag.get_vlc_http_password()
            password = self._vlc_http_password
            try:
                ReelTag.vlc_playlist_paths(port, password)
                return False, port, password
            except ConnectionError:
                pass
            command = self.player_by_label.get(label)
            if command is None:
                raise ValueError(f"{label} is not configured.")
            arguments = [
                "--no-one-instance",
                "--extraintf=http",
                "--http-host=127.0.0.1",
                f"--http-port={port}",
                f"--http-password={password}",
            ]
            process = subprocess.Popen(
                ReelTag.build_player_argv(
                    command, ReelTag.unique_media_paths(paths), arguments
                ),
                start_new_session=True,
            )
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(
                        f"{label} exited before its playlist was ready."
                    )
                try:
                    ReelTag.vlc_playlist_paths(port, password)
                    return True, port, password
                except ConnectionError:
                    time.sleep(0.1)
            raise RuntimeError(f"{label} did not start its playlist interface.")

        def add_results_to_playlist(self) -> None:
            paths = [
                self.results.item(row, 0).data(
                    QtCore.Qt.ItemDataRole.UserRole
                )
                for row in range(self.results.rowCount())
            ]
            if not paths:
                self._show_info("No search results", "Search for videos first.")
                return
            label = self.player_picker.currentText()
            try:
                if label not in ReelTag.VLC_HTTP_PORTS:
                    raise ValueError(
                        "Adding to a running playlist is supported for VLC."
                    )
                port = ReelTag.VLC_HTTP_PORTS[label]
                password = (
                    self._vlc_http_password or ReelTag.read_vlc_http_password()
                )
                if password is None:
                    added, skipped = ReelTag.append_paths_to_vlc_mpris_playlist(
                        paths
                    )
                else:
                    try:
                        added, skipped = ReelTag.append_paths_to_vlc_playlist(
                            port, password, paths
                        )
                    except (ConnectionError, RuntimeError):
                        added, skipped = (
                            ReelTag.append_paths_to_vlc_mpris_playlist(paths)
                        )
                self.status_label.setText(
                    f"Added {added} video(s) to {label}; skipped {skipped}."
                )
            except (
                OSError,
                RuntimeError,
                ValueError,
                subprocess.SubprocessError,
            ) as error:
                self._show_error("Could not add results to playlist", str(error))

        def show_results_menu(self, point: QtCore.QPoint) -> None:
            if not self.selected_paths():
                return
            menu = QtWidgets.QMenu(self)
            menu.addAction("Play selected", self.play_selected)
            menu.addAction("Add tags", self.add_tags_to_selected)
            menu.addAction("Remove tags", self.remove_tags_from_selected)
            menu.addSeparator()
            menu.addAction(
                "Remove from library", self.remove_selected_from_library
            )
            menu.exec(self.results.viewport().mapToGlobal(point))

        def relink_videos(self) -> None:
            folder = QtWidgets.QFileDialog.getExistingDirectory(
                self, "Choose a folder to scan"
            )
            if not folder:
                return
            stop = threading.Event()
            progress = QtWidgets.QProgressDialog(
                "Scanning for displaced videos...", "Cancel", 0, 0, self
            )
            progress.setWindowTitle("Scanning for displaced videos")
            progress.setWindowModality(
                QtCore.Qt.WindowModality.ApplicationModal
            )
            progress.show()
            progress.canceled.connect(stop.set)
            self._run_task(
                ReelTag.scan_folders_for_displaced_videos,
                self.db_path,
                [Path(folder)],
                stop,
                None,
                [],
                finished=lambda result: self._relink_finished(
                    result, progress, stop
                ),
                failed=lambda message: self._relink_failed(message, progress),
            )

        def _relink_finished(
            self,
            result: object,
            progress: QtWidgets.QProgressDialog,
            stop: threading.Event,
        ) -> None:
            progress.close()
            scan_result = result
            summary = (
                f"{'Scan cancelled' if stop.is_set() else 'Scan complete'}: "
                f"{len(scan_result.relinked)} relinked, "
                f"{len(scan_result.added)} added, {scan_result.skipped} skipped, "
                f"{len(scan_result.errors)} error(s)."
            )
            self.status_label.setText(summary)
            self.refresh()
            if scan_result.errors:
                self._show_info("Scan completed with errors", summary)
            else:
                self._show_info("Scan complete", summary)

        def _relink_failed(
            self, message: str, progress: QtWidgets.QProgressDialog
        ) -> None:
            progress.close()
            self._show_error("Scan failed", message)

        def start_live_tag_bridge(self) -> None:
            try:
                bridge = ReelTag.LiveTagBridge()
                bridge.tagged_callback = self._live_tagged
                thread = threading.Thread(
                    target=bridge.serve_forever,
                    name="reeltag-qt-live-tag-bridge",
                    daemon=True,
                )
                thread.start()
                self.bridge = bridge
                self.bridge_label.setText("Bridge ready")
            except OSError as error:
                self.bridge_label.setText(f"Bridge offline: {error}")

        def _live_tagged(self, _path: str) -> None:
            self.refresh_requested.emit()

        def closeEvent(self, event: QtGui.QCloseEvent) -> None:
            if self.bridge is not None:
                self.bridge.shutdown()
                self.bridge.server_close()
            self.task_pool.clear()
            super().closeEvent(event)

        def _show_error(self, title: str, message: str) -> None:
            self.status_label.setText(message)
            QtWidgets.QMessageBox.critical(self, title, message)

        def _show_info(self, title: str, message: str) -> None:
            QtWidgets.QMessageBox.information(self, title, message)

    ReelTag.initialize_database(ReelTag.DB_PATH)
    ReelTag.rebase_portable_library(ReelTag.DB_PATH)
    application = QtWidgets.QApplication([])
    application.setDesktopFileName("reeltag")
    icon_path = Path(__file__).resolve().parent / "assets" / "reeltag.png"
    if icon_path.is_file():
        application.setWindowIcon(QtGui.QIcon(str(icon_path)))
    application.setApplicationName("Reeltag")
    application.setOrganizationName("Reeltag")
    window = ReeltagWindow()
    window.show()
    QtCore.QTimer.singleShot(0, window.activateWindow)
    QtCore.QTimer.singleShot(0, window.raise_)
    raise SystemExit(application.exec())


if __name__ == "__main__":
    main()
