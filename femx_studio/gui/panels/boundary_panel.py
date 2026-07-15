"""Boundary overview, selection, and metadata editor."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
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

from femx_studio.model import BoundarySource, BoundaryType, SurfaceModel


class BoundaryPanel(QWidget):
    """Show and edit stable boundary metadata for the current surface."""

    selection_changed = Signal(object)
    update_requested = Signal(int, str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("boundaryPanel")

        title = QLabel("Boundaries")
        title.setObjectName("panelTitle")
        self.table = QTableWidget(0, 5)
        self.table.setObjectName("boundariesTable")
        self.table.setHorizontalHeaderLabels(
            ("Color", "Name", "Type", "Source", "Triangles")
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.table.setMaximumHeight(190)

        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("boundaryNameEdit")
        self.name_edit.setEnabled(False)
        self.type_combo = QComboBox()
        self.type_combo.setObjectName("boundaryTypeCombo")
        self.type_combo.addItems(tuple(kind.value for kind in BoundaryType))
        self.type_combo.setEnabled(False)
        self.apply_button = QPushButton("Apply Boundary")
        self.apply_button.setObjectName("applyBoundaryButton")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self._request_update)

        editor = QFormLayout()
        editor.addRow("Name", self.name_edit)
        editor.addRow("Type", self.type_combo)
        editor.addRow("", self.apply_button)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.table)
        layout.addLayout(editor)

        self._surface: SurfaceModel | None = None
        self._selected_boundary_id: int | None = None
        self.table.itemSelectionChanged.connect(self._selection_changed)

    @property
    def selected_boundary_id(self) -> int | None:
        return self._selected_boundary_id

    def set_surface(self, surface: SurfaceModel) -> None:
        previous_selection = self._selected_boundary_id
        self._surface = surface
        boundary_ids = surface.boundary_ids()
        ordered = sorted(surface.boundaries.items())
        selected_row: int | None = None
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(ordered))
            for row, (boundary_id, boundary) in enumerate(ordered):
                color_item = QTableWidgetItem()
                color_item.setData(Qt.ItemDataRole.UserRole, boundary_id)
                color_item.setBackground(QColor.fromRgbF(*boundary.color))
                values = (
                    boundary.name,
                    boundary.kind.value,
                    boundary.source.value,
                    f"{np.count_nonzero(boundary_ids == boundary_id):,}",
                )
                self.table.setItem(row, 0, color_item)
                for column, value in enumerate(values, start=1):
                    self.table.setItem(row, column, QTableWidgetItem(value))
                if boundary_id == previous_selection:
                    selected_row = row
            if selected_row is not None:
                self.table.selectRow(selected_row)

        if selected_row is None:
            self._set_selected_boundary(None)
        else:
            self._set_selected_boundary(previous_selection)

    def _selection_changed(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            self._set_selected_boundary(None)
            return
        item = self.table.item(row, 0)
        boundary_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        self._set_selected_boundary(boundary_id)

    def _set_selected_boundary(self, boundary_id: int | None) -> None:
        self._selected_boundary_id = boundary_id
        if boundary_id is None or self._surface is None:
            self.name_edit.clear()
            self.name_edit.setEnabled(False)
            self.type_combo.setEnabled(False)
            self.apply_button.setEnabled(False)
            self.selection_changed.emit(None)
            return

        boundary = self._surface.boundaries[boundary_id]
        editable = boundary.source is not BoundarySource.WALL
        self.name_edit.setText(boundary.name)
        self.name_edit.setEnabled(editable)
        self.type_combo.setCurrentText(boundary.kind.value)
        self.type_combo.setEnabled(editable)
        self.apply_button.setEnabled(editable)
        self.selection_changed.emit(boundary_id)

    def _request_update(self) -> None:
        if self._selected_boundary_id is None:
            return
        self.update_requested.emit(
            self._selected_boundary_id,
            self.name_edit.text(),
            self.type_combo.currentText(),
        )
