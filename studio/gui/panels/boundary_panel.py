"""Boundary overview, selection, and metadata editor."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QEvent, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from studio.model import SurfaceModel


class BoundaryPanel(QWidget):
    """Show and edit stable boundary metadata for the current surface."""

    selection_changed = Signal(object)
    update_requested = Signal(int, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("boundaryPanel")

        title = QLabel("Boundaries")
        title.setObjectName("panelTitle")
        self.table = QTableWidget(0, 3)
        self.table.setObjectName("boundariesTable")
        self.table.setHorizontalHeaderLabels(("Tag name", "Source", "Triangles"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.setMaximumHeight(190)

        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("boundaryNameEdit")
        self.name_edit.setEnabled(False)
        self.apply_button = QPushButton("Apply")
        self.apply_button.setObjectName("applyBoundaryButton")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self._request_update)

        editor = QFormLayout()
        editor.addRow("Tag name", self.name_edit)
        editor.addRow("", self.apply_button)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.table)
        layout.addLayout(editor)

        self._surface: SurfaceModel | None = None
        self._selected_boundary_id: int | None = None
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.viewport().installEventFilter(self)

    @property
    def selected_boundary_id(self) -> int | None:
        return self._selected_boundary_id

    def select_boundary(self, boundary_id: int | None) -> None:
        """Select a boundary from another project view."""

        if boundary_id is None:
            self.table.clearSelection()
            return
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == boundary_id:
                self.table.selectRow(row)
                return
        raise ValueError(f"unknown boundary ID: {boundary_id}")

    def set_surface(self, surface: SurfaceModel) -> None:
        previous_selection = self._selected_boundary_id
        self._surface = surface
        boundary_ids = surface.boundary_ids()
        ordered = sorted(surface.boundaries.items())
        selected_row: int | None = None
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(ordered))
            for row, (boundary_id, boundary) in enumerate(ordered):
                values = (
                    boundary.name,
                    boundary.source.value,
                    f"{np.count_nonzero(boundary_ids == boundary_id):,}",
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    if column == 0:
                        item.setData(Qt.ItemDataRole.UserRole, boundary_id)
                    self.table.setItem(row, column, item)
                if boundary_id == previous_selection:
                    selected_row = row
            if selected_row is not None:
                self.table.selectRow(selected_row)

        if selected_row is None:
            self._set_selected_boundary(None)
        else:
            self._set_selected_boundary(previous_selection)

    def clear(self) -> None:
        """Remove boundary rows when no Geometry remains loaded."""

        self._surface = None
        self.table.setRowCount(0)
        self._set_selected_boundary(None)

    def _selection_changed(self) -> None:
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            self._set_selected_boundary(None)
            return
        row = selected_rows[0].row()
        item = self.table.item(row, 0)
        boundary_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        self._set_selected_boundary(boundary_id)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802, ANN001
        if (
            watched is self.table.viewport()
            and event.type() == QEvent.Type.MouseButtonPress
            and isinstance(event, QMouseEvent)
            and event.button() == Qt.MouseButton.LeftButton
        ):
            index = self.table.indexAt(event.position().toPoint())
            if index.isValid():
                item = self.table.item(index.row(), 0)
                boundary_id = (
                    item.data(Qt.ItemDataRole.UserRole) if item is not None else None
                )
                if boundary_id == self._selected_boundary_id:
                    self.table.clearSelection()
                    event.accept()
                    return True
        return super().eventFilter(watched, event)

    def _set_selected_boundary(self, boundary_id: int | None) -> None:
        self._selected_boundary_id = boundary_id
        if boundary_id is None or self._surface is None:
            self.name_edit.clear()
            self.name_edit.setEnabled(False)
            self.apply_button.setEnabled(False)
            self.selection_changed.emit(None)
            return

        boundary = self._surface.boundaries[boundary_id]
        self.name_edit.setText(boundary.name)
        self.name_edit.setEnabled(True)
        self.apply_button.setEnabled(True)
        self.selection_changed.emit(boundary_id)

    def _request_update(self) -> None:
        if self._selected_boundary_id is None:
            return
        self.update_requested.emit(
            self._selected_boundary_id,
            self.name_edit.text(),
        )
