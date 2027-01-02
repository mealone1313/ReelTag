#!/usr/bin/env python3
"""Optional PySide6 frontend for ReelTag."""

from __future__ import annotations

import os
import random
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
            self.started = threading.Event()
            self.done = threading.Event()
            self.cancel_event: threading.Event | None = None
            self.database_access = False

        @QtCore.Slot()
        def run(self) -> None:
            self.started.set()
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
            else:
                self.signals.finished.emit(result)
            finally:
                self.done.set()

    class TagCompleter(QtWidgets.QCompleter):
        def __init__(
            self,
            model: QtCore.QStringListModel,
            editor: QtWidgets.QLineEdit,
        ) -> None:
            super().__init__(model, editor)
            self.editor = editor

        def splitPath(self, path: str) -> list[str]:
            return [path.rsplit(",", 1)[-1].strip()]

        def pathFromIndex(self, index: QtCore.QModelIndex) -> str:
            text = self.editor.text()
            prefix, separator, _ = text.rpartition(",")
            completed = index.data()
            if separator:
                return f"{prefix},{completed if completed.startswith(' ') else ' ' + completed}"
            return str(completed)

    class ChooserFileModel(QtWidgets.QFileSystemModel):
        def __init__(self, parent: QtCore.QObject | None = None) -> None:
            super().__init__(parent)
            self.thumbnail_icons: dict[str, QtGui.QIcon] = {}

        def data(
            self,
            index: QtCore.QModelIndex,
            role: int = int(QtCore.Qt.ItemDataRole.DisplayRole),
        ) -> object:
            if role == int(QtCore.Qt.ItemDataRole.DecorationRole):
                icon = self.thumbnail_icons.get(self.filePath(index))
                if icon is not None:
                    return icon
            return super().data(index, role)

        def set_thumbnail(self, path: str, data: bytes) -> None:
            pixmap = QtGui.QPixmap()
            if not pixmap.loadFromData(data):
                return
            self.thumbnail_icons[path] = QtGui.QIcon(
                pixmap.scaled(
                    240,
                    135,
                    QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                    QtCore.Qt.TransformationMode.SmoothTransformation,
                )
            )
            index = self.index(path)
            if index.isValid():
                self.dataChanged.emit(
                    index,
                    index,
                    [int(QtCore.Qt.ItemDataRole.DecorationRole)],
                )

    class ChooserFilterProxy(QtCore.QSortFilterProxyModel):
        def __init__(self, mode: str, parent: QtCore.QObject | None = None) -> None:
            super().__init__(parent)
            self.mode = mode
            self.query = ""
            self.sort_field = "name"
            self.root_path = ""
            self.setDynamicSortFilter(True)

        def set_query(self, query: str) -> None:
            self.beginFilterChange()
            self.query = query.strip().casefold()
            self.endFilterChange()

        def set_sort_field(self, field: str) -> None:
            self.sort_field = field
            self.invalidate()

        def set_root_path(self, path: str) -> None:
            self.beginFilterChange()
            self.root_path = str(Path(path).resolve())
            self.endFilterChange()

        def _source_info(
            self, index: QtCore.QModelIndex
        ) -> QtCore.QFileInfo | None:
            model = self.sourceModel()
            if not isinstance(model, QtWidgets.QFileSystemModel):
                return None
            return model.fileInfo(index)

        def filterAcceptsRow(
            self, source_row: int, source_parent: QtCore.QModelIndex
        ) -> bool:
            model = self.sourceModel()
            if model is None:
                return False
            index = model.index(source_row, 0, source_parent)
            info = model.fileInfo(index)
            if (
                info.isDir()
                and self.root_path
                and Path(self.root_path).is_relative_to(info.absoluteFilePath())
            ):
                return True
            if self.query and self.query not in info.fileName().casefold():
                return False
            if info.isDir():
                return True
            suffix = info.suffix().casefold()
            if self.mode == "video":
                return suffix in {"mp4", "mov", "mkv"}
            if self.mode == "database":
                return suffix in {"sqlite3", "sqlite", "db"}
            if self.mode == "executable":
                return info.isExecutable() or suffix in {
                    "exe",
                    "bat",
                    "cmd",
                    "sh",
                    "appimage",
                }
            return False

        def lessThan(
            self, left: QtCore.QModelIndex, right: QtCore.QModelIndex
        ) -> bool:
            left_info = self._source_info(left)
            right_info = self._source_info(right)
            if left_info is None or right_info is None:
                return super().lessThan(left, right)
            if left_info.isDir() != right_info.isDir():
                if self.sortOrder() == QtCore.Qt.SortOrder.DescendingOrder:
                    return not left_info.isDir()
                return left_info.isDir()
            if self.sort_field == "size":
                result = left_info.size() < right_info.size()
            elif self.sort_field == "modified":
                result = (
                    left_info.lastModified().toSecsSinceEpoch()
                    < right_info.lastModified().toSecsSinceEpoch()
                )
            elif self.sort_field == "type":
                result = (
                    left_info.suffix().casefold()
                    < right_info.suffix().casefold()
                )
            else:
                result = left_info.fileName().casefold() < right_info.fileName().casefold()
            if result is False and self.sort_field == "name":
                return left_info.fileName().casefold() == (
                    right_info.fileName().casefold()
                ) and left_info.fileName() < right_info.fileName()
            return result

    class ChooserListView(QtWidgets.QListView):
        activation_requested = QtCore.Signal()

        def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
            if event.key() in {
                QtCore.Qt.Key.Key_Return,
                QtCore.Qt.Key.Key_Enter,
            }:
                self.activation_requested.emit()
                event.accept()
                return
            super().keyPressEvent(event)

    class ReelTagChooser(QtWidgets.QDialog):
        def __init__(
            self,
            parent: QtWidgets.QWidget | None,
            title: str,
            initial_directory: Path,
            mode: str,
            multiple: bool,
        ) -> None:
            super().__init__(parent)
            self.mode = mode
            self.multiple = multiple
            self.selected_paths: list[str] = []
            self.history: list[str] = []
            self.history_index = -1
            self.thumbnail_tasks: list[BackgroundTask] = []
            self.setWindowTitle(title)
            self.setModal(True)
            self.resize(1120, 760)
            self.setObjectName("reelTagChooser")

            self.file_model = ChooserFileModel(self)
            self.file_model.setResolveSymlinks(True)
            self.file_model.setIconProvider(QtWidgets.QFileIconProvider())
            self.proxy = ChooserFilterProxy(mode, self)
            self.proxy.setSourceModel(self.file_model)

            self.location_list = QtWidgets.QListWidget()
            self.location_list.setObjectName("chooserLocations")
            self.location_list.setAccessibleName("Locations")
            self.location_list.setSelectionMode(
                QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
            )
            self.location_list.itemActivated.connect(self._activate_location)

            self.path_edit = QtWidgets.QLineEdit()
            self.path_edit.setAccessibleName("Current folder path")
            self.path_edit.setPlaceholderText("Current folder")
            self.path_edit.returnPressed.connect(
                lambda: self.navigate_to(Path(self.path_edit.text()), record=True)
            )
            self.search_edit = QtWidgets.QLineEdit()
            self.search_edit.setAccessibleName("Search this folder")
            self.search_edit.setPlaceholderText("Search this folder")
            self.search_edit.textChanged.connect(self._search_changed)

            self.back_button = self._icon_button(
                QtWidgets.QStyle.StandardPixmap.SP_ArrowBack, "Go back"
            )
            self.forward_button = self._icon_button(
                QtWidgets.QStyle.StandardPixmap.SP_ArrowForward, "Go forward"
            )
            self.up_button = self._icon_button(
                QtWidgets.QStyle.StandardPixmap.SP_ArrowUp, "Go to parent folder"
            )
            self.back_button.clicked.connect(self.go_back)
            self.forward_button.clicked.connect(self.go_forward)
            self.up_button.clicked.connect(self.go_up)

            self.sort_picker = QtWidgets.QComboBox()
            self.sort_picker.addItems(["Name", "Modified", "Size", "Type"])
            self.sort_picker.currentTextChanged.connect(self._change_sort)
            self.ascending_button = QtWidgets.QCheckBox("Ascending")
            self.ascending_button.setChecked(True)
            self.ascending_button.toggled.connect(self._change_sort_order)
            self.hidden_button = QtWidgets.QCheckBox("Hidden files")
            self.hidden_button.toggled.connect(self._set_hidden_files)
            self.grid_button = QtWidgets.QPushButton("Grid")
            self.list_button = QtWidgets.QPushButton("List")
            self.grid_button.setCheckable(True)
            self.list_button.setCheckable(True)
            view_group = QtWidgets.QButtonGroup(self)
            view_group.addButton(self.grid_button)
            view_group.addButton(self.list_button)
            view_group.setExclusive(True)
            self.grid_button.setChecked(True)
            self.grid_button.clicked.connect(lambda: self.set_view("grid"))
            self.list_button.clicked.connect(lambda: self.set_view("list"))

            toolbar = QtWidgets.QHBoxLayout()
            toolbar.setContentsMargins(0, 0, 0, 0)
            toolbar.addWidget(self.back_button)
            toolbar.addWidget(self.forward_button)
            toolbar.addWidget(self.path_edit, 1)
            toolbar.addWidget(self.up_button)
            toolbar.addWidget(self.search_edit)

            controls = QtWidgets.QHBoxLayout()
            controls.setContentsMargins(0, 0, 0, 0)
            controls.addWidget(self.grid_button)
            controls.addWidget(self.list_button)
            controls.addStretch()
            controls.addWidget(QtWidgets.QLabel("Sort"))
            controls.addWidget(self.sort_picker)
            controls.addWidget(self.ascending_button)
            controls.addWidget(self.hidden_button)

            self.file_view = ChooserListView()
            self.file_view.setObjectName("chooserFiles")
            self.file_view.setAccessibleName(self._view_accessible_name())
            self.file_view.setModel(self.proxy)
            self.file_view.setSelectionMode(
                QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection
                if multiple
                else QtWidgets.QAbstractItemView.SelectionMode.SingleSelection
            )
            self.file_view.setEditTriggers(
                QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
            )
            self.file_view.setTextElideMode(
                QtCore.Qt.TextElideMode.ElideMiddle
            )
            self.file_view.doubleClicked.connect(self._activate_item)
            self.file_view.activation_requested.connect(self.open_selected)
            self.file_view.selectionModel().selectionChanged.connect(
                self._selection_changed
            )
            self.set_view("grid")

            self.selection_label = QtWidgets.QLabel(self._selection_text())
            self.selection_label.setObjectName("chooserSelection")
            self.open_button = QtWidgets.QPushButton(
                "Choose folder" if mode == "folder" else "Open"
            )
            self.open_button.setProperty("primary", True)
            self.open_button.clicked.connect(self.open_selected)
            cancel_button = QtWidgets.QPushButton("Cancel")
            cancel_button.clicked.connect(self.reject)

            footer = QtWidgets.QHBoxLayout()
            footer.addWidget(self.selection_label, 1)
            footer.addWidget(cancel_button)
            footer.addWidget(self.open_button)

            main = QtWidgets.QWidget()
            main_layout = QtWidgets.QVBoxLayout(main)
            main_layout.setContentsMargins(14, 14, 14, 14)
            main_layout.setSpacing(10)
            main_layout.addLayout(toolbar)
            main_layout.addLayout(controls)
            main_layout.addWidget(self.file_view, 1)
            main_layout.addLayout(footer)

            shell = QtWidgets.QHBoxLayout(self)
            shell.setContentsMargins(0, 0, 0, 0)
            shell.setSpacing(0)
            shell.addWidget(self.location_list)
            shell.addWidget(main, 1)

            self._populate_locations()
            self._configure_shortcuts()
            self._apply_theme()
            self._set_hidden_files(False)
            self._selection_changed()
            self.navigate_to(initial_directory, record=True)
            self.file_model.directoryLoaded.connect(self._load_visible_thumbnails)
            self.file_view.setFocus()

        def _icon_button(
            self, icon: QtWidgets.QStyle.StandardPixmap, label: str
        ) -> QtWidgets.QPushButton:
            button = QtWidgets.QPushButton()
            button.setIcon(
                self.style().standardIcon(icon)
            )
            button.setAccessibleName(label)
            button.setToolTip(label)
            return button

        def _view_accessible_name(self) -> str:
            if self.mode == "video":
                return "Video files"
            if self.mode == "executable":
                return "Executable files"
            if self.mode == "database":
                return "ReelTag database backups"
            return "Folders"

        def _selection_text(self) -> str:
            if self.mode == "video":
                return "Select videos. Ctrl+click toggles; Shift+click selects a range."
            if self.mode == "folder":
                return "Select a folder or open the current folder."
            return "Select one file."

        def _populate_locations(self) -> None:
            standard_locations = (
                ("Home", QtCore.QStandardPaths.StandardLocation.HomeLocation),
                ("Desktop", QtCore.QStandardPaths.StandardLocation.DesktopLocation),
                (
                    "Documents",
                    QtCore.QStandardPaths.StandardLocation.DocumentsLocation,
                ),
                ("Downloads", QtCore.QStandardPaths.StandardLocation.DownloadLocation),
                ("Music", QtCore.QStandardPaths.StandardLocation.MusicLocation),
                (
                    "Pictures",
                    QtCore.QStandardPaths.StandardLocation.PicturesLocation,
                ),
                ("Videos", QtCore.QStandardPaths.StandardLocation.MoviesLocation),
            )
            seen: set[str] = set()
            for label, location in standard_locations:
                paths = QtCore.QStandardPaths.standardLocations(location)
                if not paths:
                    continue
                path = Path(paths[0]).expanduser()
                key = str(path)
                if path.exists() and key not in seen:
                    item = QtWidgets.QListWidgetItem(label)
                    item.setData(QtCore.Qt.ItemDataRole.UserRole, key)
                    self.location_list.addItem(item)
                    seen.add(key)
            root = QtCore.QDir.rootPath()
            if root and root not in seen:
                item = QtWidgets.QListWidgetItem("Computer")
                item.setData(QtCore.Qt.ItemDataRole.UserRole, root)
                self.location_list.addItem(item)
                seen.add(root)
            for volume in QtCore.QStorageInfo.mountedVolumes():
                if not volume.isValid() or not volume.isReady():
                    continue
                path = volume.rootPath()
                if path in seen:
                    continue
                label = volume.displayName() or Path(path).name or path
                item = QtWidgets.QListWidgetItem(str(label))
                item.setData(QtCore.Qt.ItemDataRole.UserRole, path)
                self.location_list.addItem(item)
                seen.add(path)
            self.location_list.setFixedWidth(190)

        def _activate_location(self, item: QtWidgets.QListWidgetItem) -> None:
            path = item.data(QtCore.Qt.ItemDataRole.UserRole)
            if isinstance(path, str):
                self.navigate_to(Path(path), record=True)

        def _search_changed(self, query: str) -> None:
            self.proxy.set_query(query)
            source_index = self.file_model.index(self.path_edit.text())
            self.file_view.setRootIndex(self.proxy.mapFromSource(source_index))

        def _configure_shortcuts(self) -> None:
            if self.multiple:
                select_all = QtGui.QShortcut(
                    QtGui.QKeySequence.StandardKey.SelectAll, self
                )
                select_all.setContext(
                    QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut
                )
                select_all.activated.connect(self.file_view.selectAll)
            for key, action in (
                (QtGui.QKeySequence.StandardKey.Open, self.open_selected),
                (QtGui.QKeySequence(QtCore.Qt.Key.Key_Return), self.open_selected),
                (QtGui.QKeySequence(QtCore.Qt.Key.Key_Enter), self.open_selected),
            ):
                shortcut = QtGui.QShortcut(key, self.file_view)
                shortcut.setContext(
                    QtCore.Qt.ShortcutContext.WidgetShortcut
                )
                shortcut.activated.connect(action)
            go_back = QtGui.QShortcut(
                QtGui.QKeySequence("Alt+Left"), self
            )
            go_back.activated.connect(self.go_back)
            go_forward = QtGui.QShortcut(
                QtGui.QKeySequence("Alt+Right"), self
            )
            go_forward.activated.connect(self.go_forward)

        def navigate_to(self, directory: Path, record: bool) -> None:
            path = directory.expanduser().resolve()
            if not path.is_dir():
                self.selection_label.setText(f"Folder not found: {path}")
                return
            path_text = str(path)
            source_index = self.file_model.setRootPath(path_text)
            self.proxy.set_root_path(path_text)
            self.file_view.setRootIndex(self.proxy.mapFromSource(source_index))
            self.path_edit.setText(path_text)
            if record:
                self.history = self.history[: self.history_index + 1]
                if not self.history or self.history[-1] != path_text:
                    self.history.append(path_text)
                self.history_index = len(self.history) - 1
            self.back_button.setEnabled(self.history_index > 0)
            self.forward_button.setEnabled(
                0 <= self.history_index < len(self.history) - 1
            )
            self.search_edit.clear()
            self.file_view.clearSelection()
            self._load_visible_thumbnails(path_text)

        def go_back(self) -> None:
            if self.history_index > 0:
                self.history_index -= 1
                self.navigate_to(Path(self.history[self.history_index]), record=False)

        def go_forward(self) -> None:
            if self.history_index < len(self.history) - 1:
                self.history_index += 1
                self.navigate_to(Path(self.history[self.history_index]), record=False)

        def go_up(self) -> None:
            parent = Path(self.path_edit.text()).parent
            self.navigate_to(parent, record=True)

        def set_view(self, view: str) -> None:
            if view == "list":
                self.file_view.setViewMode(QtWidgets.QListView.ViewMode.ListMode)
                self.file_view.setFlow(QtWidgets.QListView.Flow.TopToBottom)
                self.file_view.setWrapping(False)
                self.file_view.setIconSize(QtCore.QSize(48, 30))
                self.file_view.setSpacing(4)
                self.file_view.setGridSize(QtCore.QSize())
            else:
                self.file_view.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
                self.file_view.setFlow(QtWidgets.QListView.Flow.LeftToRight)
                self.file_view.setWrapping(True)
                self.file_view.setIconSize(QtCore.QSize(160, 96))
                self.file_view.setGridSize(QtCore.QSize(182, 138))
                self.file_view.setSpacing(8)

        def _set_hidden_files(self, enabled: bool) -> None:
            filters = (
                QtCore.QDir.Filter.AllDirs
                | QtCore.QDir.Filter.Files
                | QtCore.QDir.Filter.NoDotAndDotDot
            )
            if enabled:
                filters |= (
                    QtCore.QDir.Filter.Hidden | QtCore.QDir.Filter.System
                )
            self.file_model.setFilter(filters)

        def _change_sort(self, label: str) -> None:
            self.proxy.set_sort_field(label.casefold())
            self._change_sort_order(self.ascending_button.isChecked())

        def _change_sort_order(self, ascending: bool) -> None:
            self.proxy.sort(
                0,
                QtCore.Qt.SortOrder.AscendingOrder
                if ascending
                else QtCore.Qt.SortOrder.DescendingOrder,
            )

        def _source_index(
            self, proxy_index: QtCore.QModelIndex
        ) -> QtCore.QModelIndex:
            return self.proxy.mapToSource(proxy_index)

        def _activate_item(self, index: QtCore.QModelIndex) -> None:
            source_index = self._source_index(index)
            if self.file_model.isDir(source_index):
                self.navigate_to(Path(self.file_model.filePath(source_index)), True)
            else:
                self.open_selected()

        def _selected_indexes(self) -> list[QtCore.QModelIndex]:
            return self.file_view.selectionModel().selectedRows()

        def _selection_changed(self, *_args: object) -> None:
            indexes = self._selected_indexes()
            files = []
            folders = []
            for index in indexes:
                source_index = self._source_index(index)
                path = self.file_model.filePath(source_index)
                if self.file_model.isDir(source_index):
                    folders.append(path)
                else:
                    files.append(path)
            if self.mode == "folder":
                count = len(folders)
                self.open_button.setEnabled(True)
                self.selection_label.setText(
                    f"{count} folder selected"
                    if count == 1
                    else "Open the current folder"
                )
            else:
                count = len(files)
                self.open_button.setEnabled(count > 0)
                self.selection_label.setText(
                    f"{count} file{'s' if count != 1 else ''} selected"
                    if count
                    else self._selection_text()
                )

        def open_selected(self) -> None:
            indexes = self._selected_indexes()
            selected = [
                self.file_model.filePath(self._source_index(index))
                for index in indexes
            ]
            if self.mode == "folder":
                folders = [
                    path
                    for path in selected
                    if Path(path).is_dir()
                ]
                self.selected_paths = folders[:1] if folders else [self.path_edit.text()]
            else:
                self.selected_paths = [
                    path for path in selected if Path(path).is_file()
                ]
                if not self.multiple:
                    self.selected_paths = self.selected_paths[:1]
                if not self.selected_paths:
                    if len(indexes) == 1:
                        source_index = self._source_index(indexes[0])
                        if self.file_model.isDir(source_index):
                            self.navigate_to(
                                Path(self.file_model.filePath(source_index)),
                                True,
                            )
                    return
            self.accept()

        def _load_visible_thumbnails(self, directory: str) -> None:
            if self.mode != "video":
                return
            source_index = self.file_model.index(directory)
            child_count = min(self.file_model.rowCount(source_index), 32)
            for row in range(child_count):
                index = self.file_model.index(row, 0, source_index)
                if self.file_model.isDir(index):
                    continue
                path = self.file_model.filePath(index)
                if (
                    Path(path).suffix.casefold() not in {".mp4", ".mov", ".mkv"}
                    or path in self.file_model.thumbnail_icons
                ):
                    continue
                task = BackgroundTask(ReelTag.generate_video_thumbnail, path)
                task.signals.finished.connect(
                    lambda data, file_path=path: self.file_model.set_thumbnail(
                        file_path, bytes(data)
                    )
                )
                task.signals.failed.connect(
                    lambda _message: None
                )
                self.thumbnail_tasks.append(task)
                QtCore.QThreadPool.globalInstance().start(task)

        def _apply_theme(self) -> None:
            dark_mode = bool(getattr(self.parent(), "dark_mode", False))
            if dark_mode:
                background = "#000510"
                panel = "#121725"
                raised = "#1C2232"
                line = "#2A5067"
                text = "#D8F4FF"
                muted = "#8FB3C5"
                accent = "#FF1493"
                selection = "#123D5B"
            else:
                background = "#0B0B0C"
                panel = "#16191D"
                raised = "#23272F"
                line = "#343942"
                text = "#F2F0EA"
                muted = "#A6AAB0"
                accent = "#C22E2E"
                selection = "#28394A"
            self.setStyleSheet(
                f"""
                QDialog#reelTagChooser, QListView, QListWidget {{
                    background: {background};
                    color: {text};
                }}
                QListWidget#chooserLocations {{
                    border-right: 1px solid {line};
                    padding: 10px 8px;
                    font-size: 12pt;
                }}
                QListWidget#chooserLocations::item {{
                    min-height: 34px;
                    padding: 5px 10px;
                    border-radius: 4px;
                }}
                QListWidget#chooserLocations::item:selected {{
                    background: {selection};
                }}
                QListView#chooserFiles {{
                    background: {panel};
                    border: 1px solid {line};
                    padding: 12px;
                    selection-background-color: {selection};
                    selection-color: {text};
                }}
                QListView#chooserFiles::item {{
                    padding: 7px;
                    border: 1px solid transparent;
                    border-radius: 5px;
                }}
                QListView#chooserFiles::item:selected {{
                    border-color: {accent};
                }}
                QLineEdit, QComboBox {{
                    min-height: 34px;
                    padding: 0 10px;
                    border: 1px solid {line};
                    border-radius: 4px;
                    background: {raised};
                    color: {text};
                    selection-background-color: {selection};
                }}
                QPushButton {{
                    min-height: 34px;
                    padding: 0 12px;
                    border: 1px solid {line};
                    border-radius: 4px;
                    background: {raised};
                    color: {text};
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    border-color: #4EA8DE;
                }}
                QPushButton:checked, QPushButton[primary="true"] {{
                    border-color: {accent};
                    background: {accent};
                    color: white;
                }}
                QCheckBox, QLabel {{
                    color: {muted};
                }}
                QLabel#chooserSelection {{
                    font-weight: 600;
                }}
                """
            )

        @classmethod
        def choose_paths(
            cls,
            parent: QtWidgets.QWidget | None,
            title: str,
            initial_directory: Path,
            mode: str,
            multiple: bool = False,
        ) -> list[str]:
            chooser = cls(parent, title, initial_directory, mode, multiple)
            if chooser.exec() == QtWidgets.QDialog.DialogCode.Accepted:
                return chooser.selected_paths
            return []

    def _open_data_directory(db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(db_path.parent)))

    def _choose_database_backup(db_path: Path, parent: QtWidgets.QWidget | None):
        initial = ReelTag.database_backup_directory(db_path)
        if not initial.is_dir():
            initial = db_path.parent
        paths = ReelTagChooser.choose_paths(
            parent,
            "Choose a ReelTag database backup",
            initial,
            "database",
        )
        return Path(paths[0]) if paths else None

    def _show_database_recovery(
        db_path: Path,
        error: Exception,
        parent: QtWidgets.QWidget | None = None,
    ) -> bool:
        while True:
            dialog = QtWidgets.QMessageBox(parent)
            dialog.setIcon(QtWidgets.QMessageBox.Icon.Critical)
            dialog.setWindowTitle("ReelTag library unavailable")
            dialog.setText("ReelTag could not safely open its library database.")
            dialog.setInformativeText(
                f"Data path:\n{db_path}\n\n"
                "You can open the data folder, restore a backup, or create a new "
                "database after ReelTag preserves the original file."
            )
            dialog.setDetailedText(str(error))
            open_button = dialog.addButton(
                "Open data folder", QtWidgets.QMessageBox.ButtonRole.ActionRole
            )
            restore_button = dialog.addButton(
                "Restore backup...", QtWidgets.QMessageBox.ButtonRole.ActionRole
            )
            reset_button = dialog.addButton(
                "Preserve original and reset",
                QtWidgets.QMessageBox.ButtonRole.DestructiveRole,
            )
            dialog.addButton(QtWidgets.QMessageBox.StandardButton.Close)
            dialog.exec()
            clicked = dialog.clickedButton()
            if clicked is open_button:
                try:
                    _open_data_directory(db_path)
                except (OSError, RuntimeError) as open_error:
                    error = open_error
                continue
            if clicked is restore_button:
                backup = _choose_database_backup(db_path, parent)
                if backup is None:
                    continue
                try:
                    ReelTag.restore_database_backup(db_path, backup)
                    QtWidgets.QMessageBox.information(
                        parent,
                        "Database restored",
                        f"Restored {backup}.\nThe previous database was preserved.",
                    )
                    return True
                except (OSError, sqlite3.Error, RuntimeError) as restore_error:
                    error = restore_error
                    continue
            if clicked is reset_button:
                answer = QtWidgets.QMessageBox.question(
                    parent,
                    "Preserve original and reset",
                    "ReelTag will rename the current database and related sidecar "
                    "files, then create a new empty library. No media files will "
                    "be touched. Continue?",
                    QtWidgets.QMessageBox.StandardButton.Yes
                    | QtWidgets.QMessageBox.StandardButton.No,
                    QtWidgets.QMessageBox.StandardButton.No,
                )
                if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                    continue
                try:
                    preserved = ReelTag.reset_database_preserving_original(db_path)
                    QtWidgets.QMessageBox.information(
                        parent,
                        "New library created",
                        "The original database was preserved at:\n"
                        f"{preserved or 'no original file existed'}",
                    )
                    return True
                except (OSError, sqlite3.Error, RuntimeError) as reset_error:
                    error = reset_error
                    continue
            return False

    class ReelTagWindow(QtWidgets.QMainWindow):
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
            self.library_video_count = 0
            self.player_by_label: dict[str, tuple[str, ...] | None] = {
                "System default": None
            }
            self.player_by_label.update(ReelTag.available_media_players())
            self._vlc_http_password: str | None = None
            self.bridge: ReelTag.LiveTagBridge | None = None
            self.bridge_thread: threading.Thread | None = None
            self._live_bridge_enabled = start_bridge
            self.task_pool = QtCore.QThreadPool.globalInstance()
            self.dark_mode = False
            self.tasks: list[BackgroundTask] = []
            self._closing = threading.Event()
            self.runtime_stop = threading.Event()
            self.refresh_requested.connect(self.refresh)
            self.chooser_type = ReelTagChooser
            self._build_ui()
            self._apply_theme()
            self.refresh()
            if start_bridge:
                self.start_live_tag_bridge()

        def _build_ui(self) -> None:
            self.setWindowTitle("ReelTag")
            self.resize(*ReelTag.MAIN_WINDOW_SIZE)
            central = QtWidgets.QWidget()
            self.setCentralWidget(central)
            shell = QtWidgets.QHBoxLayout(central)
            shell.setContentsMargins(0, 0, 0, 0)
            shell.setSpacing(0)

            rail = QtWidgets.QFrame()
            rail.setObjectName("workspaceRail")
            rail.setFixedWidth(92)
            rail_layout = QtWidgets.QVBoxLayout(rail)
            rail_layout.setContentsMargins(10, 18, 10, 14)
            rail_layout.setSpacing(6)
            rail_brand = QtWidgets.QLabel("RT")
            rail_brand.setObjectName("railBrand")
            rail_brand.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            rail_layout.addWidget(rail_brand)
            rail_layout.addSpacing(12)
            for label, action in (
                ("Library", self.clear_search),
                ("Add videos", self.add_videos),
                ("Add folder", self.add_folder),
                ("Tags", lambda: self.tag_entry.setFocus()),
                ("Play all", self.play_results),
                ("Relink", self.relink_videos),
                ("About", self.show_data_and_about),
            ):
                button = QtWidgets.QPushButton(label)
                button.setProperty("railAction", True)
                button.clicked.connect(action)
                rail_layout.addWidget(button)
            rail_layout.addStretch()
            self.library_label = QtWidgets.QLabel("0 videos")
            self.library_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.library_label.setObjectName("libraryCount")
            rail_layout.addWidget(self.library_label)
            shell.addWidget(rail)

            workspace = QtWidgets.QWidget()
            workspace_layout = QtWidgets.QVBoxLayout(workspace)
            workspace_layout.setContentsMargins(20, 18, 20, 14)
            workspace_layout.setSpacing(10)
            header = QtWidgets.QHBoxLayout()
            heading = QtWidgets.QVBoxLayout()
            title = QtWidgets.QLabel("Library queue")
            title.setObjectName("pageTitle")
            subtitle = QtWidgets.QLabel(
                "Search, select, tag, and play without leaving the results."
            )
            subtitle.setObjectName("muted")
            heading.addWidget(title)
            heading.addWidget(subtitle)
            header.addLayout(heading, 1)
            add_button = QtWidgets.QPushButton("+ Add videos")
            add_button.setProperty("primary", True)
            add_button.clicked.connect(self.add_videos)
            header.addWidget(add_button)
            workspace_layout.addLayout(header)

            search_bar = QtWidgets.QFrame()
            search_bar.setObjectName("searchBar")
            search_layout = QtWidgets.QHBoxLayout(search_bar)
            search_layout.setContentsMargins(10, 8, 10, 8)
            search_layout.setSpacing(8)
            self.category_picker = QtWidgets.QComboBox()
            self.category_picker.addItem("All categories")
            self.category_picker.currentTextChanged.connect(self.refresh)
            self.search_entry = QtWidgets.QLineEdit()
            self.search_entry.setPlaceholderText("Search tags or filenames")
            self.search_entry.setAccessibleName("Search tags")
            self.search_entry.returnPressed.connect(self.search)
            search_button = QtWidgets.QPushButton("Search")
            search_button.setProperty("primary", True)
            search_button.clicked.connect(self.search)
            clear_button = QtWidgets.QPushButton("Clear")
            clear_button.clicked.connect(self.clear_search)
            search_layout.addWidget(self.search_entry, 1)
            search_layout.addWidget(self.category_picker)
            search_layout.addWidget(search_button)
            search_layout.addWidget(clear_button)
            workspace_layout.addWidget(search_bar)

            results_card = QtWidgets.QFrame()
            results_card.setObjectName("resultsWorkspace")
            results_layout = QtWidgets.QVBoxLayout(results_card)
            results_layout.setContentsMargins(0, 0, 0, 0)
            results_layout.setSpacing(0)
            results_header = QtWidgets.QHBoxLayout()
            results_header.setContentsMargins(12, 10, 12, 10)
            results_heading = QtWidgets.QLabel("Search results")
            results_heading.setObjectName("sectionTitle")
            results_header.addWidget(results_heading)
            results_header.addStretch()
            self.results_summary = QtWidgets.QLabel("Results: 0 videos")
            self.results_summary.setObjectName("muted")
            results_header.addWidget(self.results_summary)
            results_header.addSpacing(14)
            self.runtime_summary = QtWidgets.QLabel("Combined runtime: --")
            self.runtime_summary.setObjectName("muted")
            results_header.addWidget(self.runtime_summary)
            results_layout.addLayout(results_header)
            actions = QtWidgets.QHBoxLayout()
            actions.setContentsMargins(12, 6, 12, 6)
            for label, action in (
                ("Shuffle", self.shuffle_results),
                ("Clear selection", self.clear_selection),
                ("Remove from library", self.remove_selected_from_library),
            ):
                button = QtWidgets.QPushButton(label)
                button.setProperty("resultAction", True)
                button.clicked.connect(action)
                actions.addWidget(button)
            actions.addStretch()
            results_layout.addLayout(actions)
            self.results_stack = QtWidgets.QStackedWidget()
            self.results = QtWidgets.QTableWidget(0, 4)
            self.results.setAccessibleName("Video library results")
            self.results.setHorizontalHeaderLabels(
                ["Preview", "Video", "Tags", "Status"]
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
            self.results.customContextMenuRequested.connect(self.show_results_menu)
            self.results.itemSelectionChanged.connect(self.on_selection_changed)
            self.results.itemDoubleClicked.connect(lambda _item: self.play_selected())
            self.results.verticalHeader().setVisible(False)
            self.results.setAlternatingRowColors(True)
            self.results.setIconSize(QtCore.QSize(96, 54))
            header_view = self.results.horizontalHeader()
            header_view.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Fixed)
            header_view.resizeSection(0, 150)
            header_view.setSectionResizeMode(
                1, QtWidgets.QHeaderView.ResizeMode.Stretch
            )
            header_view.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Fixed)
            header_view.resizeSection(2, 200)
            header_view.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.Fixed)
            header_view.resizeSection(3, 150)
            self.results_stack.addWidget(self.results)
            empty_state = QtWidgets.QWidget()
            self.empty_state = empty_state
            empty_state.setObjectName("libraryEmptyState")
            empty_layout = QtWidgets.QVBoxLayout(empty_state)
            empty_layout.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.empty_state_label = QtWidgets.QLabel()
            self.empty_state_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            empty_layout.addWidget(self.empty_state_label)
            empty_add_button = QtWidgets.QPushButton("+ Add videos")
            empty_add_button.setProperty("primary", True)
            empty_add_button.setAccessibleName("Add videos to library")
            empty_add_button.clicked.connect(self.add_videos)
            empty_layout.addWidget(
                empty_add_button, alignment=QtCore.Qt.AlignmentFlag.AlignCenter
            )
            self.results_stack.addWidget(empty_state)
            results_layout.addWidget(self.results_stack, 1)
            workspace_layout.addWidget(results_card, 1)

            footer = QtWidgets.QHBoxLayout()
            self.status_label = QtWidgets.QLabel("Ready.")
            self.status_label.setObjectName("muted")
            footer.addWidget(self.status_label, 1)
            self.bridge_label = QtWidgets.QLabel("Bridge offline")
            self.bridge_label.setObjectName("warningBadge")
            footer.addWidget(self.bridge_label)
            self.dark_mode_check = QtWidgets.QCheckBox("Dark mode")
            self.dark_mode_check.toggled.connect(self.toggle_dark_mode)
            footer.addWidget(self.dark_mode_check)
            workspace_layout.addLayout(footer)
            shell.addWidget(workspace, 1)

            sidebar = QtWidgets.QFrame()
            sidebar.setObjectName("sidebar")
            sidebar.setFixedWidth(320)
            sidebar_layout = QtWidgets.QVBoxLayout(sidebar)
            sidebar_layout.setContentsMargins(16, 18, 16, 14)
            sidebar_layout.setSpacing(10)
            inspector_heading = QtWidgets.QLabel("Video inspector")
            inspector_heading.setObjectName("sectionTitle")
            sidebar_layout.addWidget(inspector_heading)
            self.selection_badge = QtWidgets.QLabel("No selection")
            self.selection_badge.setObjectName("warningBadge")
            sidebar_layout.addWidget(self.selection_badge)
            self.current_video_label = QtWidgets.QLabel("Current video: none")
            self.current_video_label.setObjectName("muted")
            self.current_video_label.setWordWrap(True)
            sidebar_layout.addWidget(self.current_video_label)
            sidebar_layout.addSpacing(6)
            sidebar_layout.addWidget(QtWidgets.QLabel("Media player"))
            player_row = QtWidgets.QVBoxLayout()
            self.player_picker = QtWidgets.QComboBox()
            self.player_picker.addItems(list(self.player_by_label))
            self.player_picker.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Ignored,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            player_row.addWidget(self.player_picker)
            choose_player = QtWidgets.QPushButton("Choose other...")
            choose_player.setProperty("sidebarAction", True)
            choose_player.clicked.connect(self.choose_player)
            player_row.addWidget(choose_player)
            sidebar_layout.addLayout(player_row)
            playback_row = QtWidgets.QHBoxLayout()
            for label, action in (
                ("Play all", self.play_results),
                ("Add to playlist", self.add_results_to_playlist),
            ):
                button = QtWidgets.QPushButton(label)
                button.setProperty("sidebarAction", True)
                button.clicked.connect(action)
                playback_row.addWidget(button)
            sidebar_layout.addLayout(playback_row)

            tag_box = QtWidgets.QFrame()
            tag_box.setObjectName("quickTag")
            tag_layout = QtWidgets.QVBoxLayout(tag_box)
            tag_layout.setContentsMargins(0, 12, 0, 12)
            tag_layout.setSpacing(8)
            tagging_heading = QtWidgets.QLabel("Quick tagging")
            tagging_heading.setObjectName("sectionTitle")
            tag_layout.addWidget(tagging_heading)
            self.tag_entry = QtWidgets.QLineEdit()
            self.tag_entry.setPlaceholderText("Enter comma-separated tags")
            self.tag_entry.setAccessibleName("Comma-separated tags")
            self.tag_entry.returnPressed.connect(self.add_tags_to_selected)
            self.tag_model = QtCore.QStringListModel(self)
            self.tag_completer = TagCompleter(self.tag_model, self.tag_entry)
            self.tag_completer.setCaseSensitivity(
                QtCore.Qt.CaseSensitivity.CaseInsensitive
            )
            self.tag_completer.setCompletionMode(
                QtWidgets.QCompleter.CompletionMode.PopupCompletion
            )
            self.tag_completer.setFilterMode(QtCore.Qt.MatchFlag.MatchContains)
            self.tag_entry.setCompleter(self.tag_completer)
            tag_layout.addWidget(self.tag_entry)
            tag_actions = QtWidgets.QHBoxLayout()
            self.tag_action_button = QtWidgets.QPushButton("Tag actions")
            tag_menu = QtWidgets.QMenu(self.tag_action_button)
            tag_menu.addAction("Add tags", self.add_tags_to_selected)
            tag_menu.addAction("Remove tags", self.remove_tags_from_selected)
            tag_menu.addAction("Edit video tags", self.edit_video_tags)
            self.tag_action_button.setMenu(tag_menu)
            tag_actions.addWidget(self.tag_action_button)
            tag_layout.addLayout(tag_actions)
            sidebar_layout.addWidget(tag_box)
            sidebar_layout.addStretch()
            help_text = QtWidgets.QLabel(
                "Separate tags with commas for any match; use AND to require all tags."
            )
            help_text.setObjectName("muted")
            help_text.setWordWrap(True)
            sidebar_layout.addWidget(help_text)
            shell.addWidget(sidebar)

            self.statusBar().hide()
            self._configure_shortcuts()
            try:
                self.dark_mode = ReelTag.load_dark_mode_preference()
                self.dark_mode_check.setChecked(self.dark_mode)
            except RuntimeError as error:
                self.status_label.setText(str(error))

        def _card(self) -> QtWidgets.QFrame:
            card = QtWidgets.QFrame()
            card.setObjectName("card")
            card.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
            return card

        def _configure_shortcuts(self) -> None:
            shortcuts = (
                ("Ctrl+O", self.add_videos),
                ("Ctrl+Shift+O", self.add_folder),
                ("Ctrl+F", self.search_entry.setFocus),
                ("Ctrl+R", self.refresh),
                ("Escape", self.clear_selection),
            )
            self._shortcuts = []
            for sequence, callback in shortcuts:
                shortcut = QtGui.QShortcut(QtGui.QKeySequence(sequence), self)
                shortcut.activated.connect(callback)
                self._shortcuts.append(shortcut)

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
                    font-size: 14pt;
                }}
                QFrame#sidebar, QFrame#sidebar QWidget {{
                    background: {colors["sidebar"]};
                }}
                QFrame#workspaceRail, QFrame#workspaceRail QWidget {{
                    background: {colors["sidebar"]};
                }}
                QFrame#searchBar {{
                    background: {colors["panel"]};
                    border: 1px solid {colors["border"]};
                    border-radius: 5px;
                }}
                QFrame#searchBar QWidget {{
                    background: {colors["panel"]};
                }}
                QFrame#resultsWorkspace {{
                    background: {colors["background"]};
                    border: 1px solid {colors["border"]};
                    border-radius: 5px;
                }}
                QFrame#resultsWorkspace QWidget {{
                    background: {colors["background"]};
                }}
                QFrame#quickTag {{
                    border-top: 1px solid {colors["border"]};
                    border-bottom: 1px solid {colors["border"]};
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
                    font-size: 24pt;
                    font-weight: 700;
                }}
                QLabel#brand {{
                    color: {colors["secondary"]};
                    font-size: 21pt;
                    font-weight: 700;
                }}
                QLabel#railBrand {{
                    color: {colors["secondary"]};
                    font-size: 18pt;
                    font-weight: 800;
                }}
                QLabel#sectionTitle {{
                    font-size: 13pt;
                    font-weight: 700;
                }}
                QLabel#muted {{
                    color: {colors["text_muted"]};
                }}
                QLabel#libraryCount {{
                    background: {colors["panel"]};
                    color: {colors["secondary"]};
                    padding: 5px 4px;
                    border-radius: 4px;
                    font-size: 10pt;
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
                QFrame#sidebar QPushButton[sidebarAction="true"],
                QFrame#sidebar QComboBox,
                QFrame#resultsWorkspace QPushButton[resultAction="true"] {{
                    background: {colors["panel"]};
                }}
                QFrame#sidebar QPushButton[sidebarAction="true"],
                QFrame#sidebar QComboBox {{
                    font-size: 11pt;
                    padding: 8px;
                }}
                QFrame#sidebar QPushButton[sidebarAction="true"] {{
                    padding-left: 7px;
                    padding-right: 7px;
                }}
                QFrame#workspaceRail QPushButton[railAction="true"] {{
                    min-height: 42px;
                    padding: 7px 3px;
                    border-color: transparent;
                    background: transparent;
                    color: {colors["text_muted"]};
                    font-size: 9pt;
                }}
                QFrame#workspaceRail QPushButton[railAction="true"]:hover {{
                    background: {colors["selection"]};
                    border-color: {colors["border"]};
                    color: {colors["text"]};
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

        def _show_database_error(self, error: Exception) -> None:
            self._quiesce_database_access()
            try:
                recovered = _show_database_recovery(self.db_path, error, self)
                if recovered:
                    self.refresh()
                else:
                    self.status_label.setText(
                        f"Video library unavailable: {self.db_path}"
                    )
            finally:
                if self._live_bridge_enabled and self.bridge is None:
                    self.start_live_tag_bridge()

        def _quiesce_database_access(self) -> None:
            self.stop_live_tag_bridge()
            self.task_pool.clear()
            database_tasks = [task for task in self.tasks if task.database_access]
            for task in self.tasks:
                if task.cancel_event is not None:
                    task.cancel_event.set()
            for task in database_tasks:
                if task.started.is_set():
                    task.done.wait()
                else:
                    self._task_finished(task)

        def show_data_and_about(self) -> None:
            try:
                backups = ReelTag.list_database_backups(self.db_path)
            except OSError as error:
                self._show_database_error(error)
                return
            dialog = QtWidgets.QMessageBox(self)
            dialog.setIcon(QtWidgets.QMessageBox.Icon.Information)
            dialog.setWindowTitle("Data and about ReelTag")
            dialog.setText(f"ReelTag {ReelTag.APPLICATION_VERSION}")
            dialog.setInformativeText(
                f"Database: {self.db_path}\n\n"
                f"Backups: {len(backups)} saved in "
                f"{ReelTag.database_backup_directory(self.db_path)}"
            )
            backup_button = dialog.addButton(
                "Create backup", QtWidgets.QMessageBox.ButtonRole.ActionRole
            )
            restore_button = dialog.addButton(
                "Restore backup...", QtWidgets.QMessageBox.ButtonRole.ActionRole
            )
            open_button = dialog.addButton(
                "Open data folder", QtWidgets.QMessageBox.ButtonRole.ActionRole
            )
            dialog.addButton(QtWidgets.QMessageBox.StandardButton.Close)
            dialog.exec()
            clicked = dialog.clickedButton()
            try:
                if clicked is backup_button:
                    backup = ReelTag.create_database_backup(self.db_path)
                    self._show_info(
                        "Backup created",
                        f"Database backup saved to:\n{backup}",
                    )
                elif clicked is restore_button:
                    backup = _choose_database_backup(self.db_path, self)
                    if backup is not None:
                        self._quiesce_database_access()
                        try:
                            ReelTag.restore_database_backup(self.db_path, backup)
                            self.refresh()
                            self._show_info(
                                "Database restored",
                                f"Restored {backup}. The previous database "
                                "was preserved.",
                            )
                        finally:
                            if self._live_bridge_enabled and self.bridge is None:
                                self.start_live_tag_bridge()
                elif clicked is open_button:
                    _open_data_directory(self.db_path)
            except (OSError, sqlite3.Error, RuntimeError) as error:
                self._show_error("Database operation failed", str(error))

        def _run_task(
            self,
            operation: Callable[..., object],
            *args: object,
            finished: Callable[[object], None],
            failed: Callable[[str], None] | None = None,
            cancel_event: threading.Event | None = None,
            database: bool = False,
        ) -> None:
            task = BackgroundTask(operation, *args)
            task.cancel_event = cancel_event
            task.database_access = database

            def completed(result: object) -> None:
                self._task_finished(task)
                if not self._closing.is_set():
                    finished(result)

            def failed_operation(message: str) -> None:
                self._task_finished(task)
                if self._closing.is_set():
                    return
                if failed is None:
                    self._show_error("Operation failed", message)
                else:
                    failed(message)

            task.signals.finished.connect(completed)
            task.signals.failed.connect(failed_operation)
            self.tasks.append(task)
            self.task_pool.start(task)

        def _task_finished(self, task: BackgroundTask) -> None:
            if task in self.tasks:
                self.tasks.remove(task)

        def refresh(self, *_args: object) -> None:
            try:
                ReelTag.initialize_database(self.db_path)
                count = ReelTag.get_library_video_count(self.db_path)
                self.library_video_count = count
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
                    f"{count} video{'' if count == 1 else 's'}"
                )
                query = self.search_entry.text().strip()
                category = self._selected_category()
                self.tag_model.setStringList(
                    ReelTag.get_category_tags(self.db_path, category)
                )
                if query or category or not self.imported_paths:
                    self._display_videos(
                        ReelTag.search_videos(self.db_path, query, category)
                    )
                elif self.imported_paths:
                    self._display_videos(
                        ReelTag.get_videos_by_paths(self.db_path, self.imported_paths)
                    )
            except (OSError, sqlite3.Error, RuntimeError) as error:
                self._show_database_error(error)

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
                self.status_label.setText(f"Found {self.results.rowCount()} video(s).")
            except (OSError, sqlite3.Error, RuntimeError) as error:
                self._show_error("Search failed", str(error))

        def clear_search(self) -> None:
            self.search_entry.clear()
            self.category_picker.setCurrentIndex(0)
            self.imported_paths = []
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
            self.runtime_summary.setText("Combined runtime: calculating...")
            paths = [path for path, _tags in videos]
            self.runtime_stop.set()
            self.runtime_stop = threading.Event()
            self._run_task(
                ReelTag.combined_video_runtime,
                paths,
                self.runtime_stop,
                finished=lambda result: self._runtime_loaded(result, paths),
                failed=lambda message: self.runtime_summary.setText(
                    f"Combined runtime unavailable: {message}"
                ),
                cancel_event=self.runtime_stop,
            )
            if videos:
                self.results_stack.setCurrentWidget(self.results)
            else:
                if self.library_video_count:
                    self.empty_state_label.setText(
                        "No videos match the current search or category."
                    )
                else:
                    self.empty_state_label.setText(
                        "Your library is empty.\nAdd videos to start organizing them."
                    )
                self.results_stack.setCurrentWidget(self.empty_state)
            self.on_selection_changed()

        def _runtime_loaded(self, result: object, paths: list[str]) -> None:
            current_paths = [
                self.results.item(row, 0).data(QtCore.Qt.ItemDataRole.UserRole)
                for row in range(self.results.rowCount())
            ]
            if current_paths != paths:
                return
            runtime = result
            if runtime.measured == 0:
                self.runtime_summary.setText("Combined runtime: unavailable")
                return
            summary = (
                f"Combined runtime: {ReelTag.format_video_runtime(runtime.seconds)}"
            )
            if runtime.unavailable:
                summary += f" ({runtime.unavailable} unavailable)"
            self.runtime_summary.setText(summary)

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
            self.current_video_label.setText(f"Current video: {Path(paths[0]).name}")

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
            paths = self.chooser_type.choose_paths(
                self,
                "Choose videos to add to your library",
                Path.home(),
                "video",
                multiple=True,
            )
            if not paths:
                return
            self.status_label.setText(
                f"Adding {len(paths)} video(s). Hashing files may take a while..."
            )
            stop = threading.Event()
            progress = QtWidgets.QProgressDialog(
                f"Validating and adding {len(paths)} video(s)...",
                "Cancel",
                0,
                0,
                self,
            )
            progress.setWindowTitle("Add videos")
            progress.setWindowModality(QtCore.Qt.WindowModality.ApplicationModal)
            progress.canceled.connect(stop.set)
            progress.show()
            self._run_task(
                ReelTag.register_videos,
                self.db_path,
                paths,
                stop,
                finished=lambda result: self._videos_added(result, progress),
                failed=lambda message: self._video_add_failed(message, progress, stop),
                cancel_event=stop,
                database=True,
            )

        def _videos_added(
            self, result: object, progress: QtWidgets.QProgressDialog
        ) -> None:
            progress.close()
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

        def _video_add_failed(
            self,
            message: str,
            progress: QtWidgets.QProgressDialog,
            stop: threading.Event,
        ) -> None:
            cancelled = stop.is_set()
            progress.close()
            if cancelled or "cancelled" in message.casefold():
                self.status_label.setText("Import cancelled; no files were added.")
                return
            self._show_error("Could not add videos", message)

        def _entered_tags(self) -> list[str] | None:
            tags = [
                tag.strip() for tag in self.tag_entry.text().split(",") if tag.strip()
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
                self.status_label.setText(f"Added tags to {len(paths)} video(s).")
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
                removed = ReelTag.remove_video_tags(self.db_path, paths, tags)
                self.tag_entry.clear()
                self.refresh()
                self.status_label.setText(f"Removed {removed} tag assignment(s).")
            except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
                self._show_error("Could not remove tags", str(error))

        def edit_video_tags(self) -> None:
            paths = self.selected_paths()
            if len(paths) != 1:
                self._show_info("Select a video", "Select one video to edit its tags.")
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
                    self.results.item(row, 0).data(QtCore.Qt.ItemDataRole.UserRole),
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
                removed = ReelTag.remove_videos_from_library(self.db_path, paths)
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
            paths = self.chooser_type.choose_paths(
                self,
                "Choose a media player executable",
                Path.home(),
                "executable",
            )
            path = paths[0] if paths else ""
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
                self.results.item(row, 0).data(QtCore.Qt.ItemDataRole.UserRole)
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
                    started, port, password = self._start_vlc_interface(label, paths)
                    if not started:
                        ReelTag.replace_vlc_playlist(port, password, paths)
                else:
                    subprocess.Popen(
                        ReelTag.build_player_argv(command, paths),
                        start_new_session=True,
                    )
                self.status_label.setText(f"Sent {len(paths)} video(s) to {label}.")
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
                    raise RuntimeError(f"{label} exited before its playlist was ready.")
                try:
                    ReelTag.vlc_playlist_paths(port, password)
                    return True, port, password
                except ConnectionError:
                    time.sleep(0.1)
            raise RuntimeError(f"{label} did not start its playlist interface.")

        def add_results_to_playlist(self) -> None:
            paths = [
                self.results.item(row, 0).data(QtCore.Qt.ItemDataRole.UserRole)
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
                password = self._vlc_http_password or ReelTag.read_vlc_http_password()
                if password is None:
                    added, skipped = ReelTag.append_paths_to_vlc_mpris_playlist(paths)
                else:
                    try:
                        added, skipped = ReelTag.append_paths_to_vlc_playlist(
                            port, password, paths
                        )
                    except (ConnectionError, RuntimeError):
                        added, skipped = ReelTag.append_paths_to_vlc_mpris_playlist(
                            paths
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
            menu.addAction("Remove from library", self.remove_selected_from_library)
            menu.exec(self.results.viewport().mapToGlobal(point))

        def add_folder(self) -> None:
            folders = self.chooser_type.choose_paths(
                self,
                "Choose a folder to add recursively",
                Path.home(),
                "folder",
            )
            if folders:
                self._scan_folders_for_videos(
                    [Path(folders[0])], "Add video folder", atomic=True
                )

        def relink_videos(self) -> None:
            folders = self.chooser_type.choose_paths(
                self,
                "Choose a folder to scan",
                Path.home(),
                "folder",
            )
            if folders:
                self._scan_folders_for_videos([Path(folders[0])], "Relink videos")

        def _scan_folders_for_videos(
            self, folders: list[Path], title: str, atomic: bool = False
        ) -> None:
            stop = threading.Event()
            progress = QtWidgets.QProgressDialog(
                "Scanning for displaced videos...", "Cancel", 0, 0, self
            )
            progress.setWindowTitle(title)
            progress.setWindowModality(QtCore.Qt.WindowModality.ApplicationModal)
            progress.show()
            progress.canceled.connect(stop.set)
            self._run_task(
                ReelTag.scan_folders_for_displaced_videos,
                self.db_path,
                folders,
                stop,
                None,
                [],
                atomic,
                finished=lambda result: self._relink_finished(result, progress, stop),
                failed=lambda message: self._relink_failed(message, progress),
                cancel_event=stop,
                database=True,
            )

        def _relink_finished(
            self,
            result: object,
            progress: QtWidgets.QProgressDialog,
            stop: threading.Event,
        ) -> None:
            cancelled = stop.is_set()
            progress.close()
            scan_result = result
            summary = (
                f"{'Scan cancelled' if cancelled else 'Scan complete'}: "
                f"{len(scan_result.relinked)} relinked, "
                f"{len(scan_result.added)} added, {scan_result.skipped} skipped, "
                f"{len(scan_result.errors)} error(s)."
            )
            self.status_label.setText(summary)
            self.imported_paths = []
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
            if self.bridge is not None:
                return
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
                self.bridge_thread = thread
                self.bridge_label.setText("Bridge ready")
            except OSError as error:
                self.bridge_label.setText(f"Bridge offline: {error}")

        def stop_live_tag_bridge(self) -> None:
            if self.bridge is None:
                return
            self.bridge.shutdown()
            self.bridge.server_close()
            if self.bridge_thread is not None:
                self.bridge_thread.join(timeout=5)
            self.bridge = None
            self.bridge_thread = None
            self.bridge_label.setText("Bridge offline")

        def _live_tagged(self, _path: str) -> None:
            self.refresh_requested.emit()

        def closeEvent(self, event: QtGui.QCloseEvent) -> None:
            self._closing.set()
            self.stop_live_tag_bridge()
            self.runtime_stop.set()
            self.task_pool.clear()
            for task in self.tasks:
                if task.cancel_event is not None:
                    task.cancel_event.set()
            self.task_pool.waitForDone(3000)
            super().closeEvent(event)

        def _show_error(self, title: str, message: str) -> None:
            self.status_label.setText(message)
            QtWidgets.QMessageBox.critical(self, title, message)

        def _show_info(self, title: str, message: str) -> None:
            QtWidgets.QMessageBox.information(self, title, message)

    application = QtWidgets.QApplication([])
    application.setDesktopFileName("reeltag")
    icon_path = Path(__file__).resolve().parent / "assets" / "ReelTag.png"
    if icon_path.is_file():
        application.setWindowIcon(QtGui.QIcon(str(icon_path)))
    application.setApplicationName("ReelTag")
    application.setOrganizationName("ReelTag")
    try:
        ReelTag.initialize_database(ReelTag.DB_PATH)
        ReelTag.rebase_portable_library(ReelTag.DB_PATH)
    except (OSError, sqlite3.Error, RuntimeError) as error:
        if not _show_database_recovery(ReelTag.DB_PATH, error):
            raise SystemExit(1) from error
    window = ReelTagWindow()
    window.show()
    QtCore.QTimer.singleShot(0, window.activateWindow)
    QtCore.QTimer.singleShot(0, window.raise_)
    raise SystemExit(application.exec())


if __name__ == "__main__":
    main()
