"""Existing-opening detection and capping controls."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from studio.processing import OpeningLoop


class OpeningsPanel(QWidget):
    """List detected boundary loops and request cap creation."""

    detect_requested = Signal()
    cap_all_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("openingsPanel")

        title = QLabel("Existing Openings")
        title.setObjectName("panelTitle")
        self.status_value = QLabel("Load a surface to detect openings")
        self.status_value.setObjectName("openingsStatus")
        self.status_value.setWordWrap(True)

        self.table = QTableWidget(0, 4)
        self.table.setObjectName("openingsTable")
        self.table.setHorizontalHeaderLabels(("Opening", "Edges", "Area", "Centroid"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.Stretch
        )
        self.table.setMaximumHeight(170)

        self.detect_button = QPushButton("Detect Openings")
        self.detect_button.setObjectName("detectOpeningsButton")
        self.detect_button.setEnabled(False)
        self.detect_button.clicked.connect(self.detect_requested)

        self.cap_all_button = QPushButton("Create Caps")
        self.cap_all_button.setObjectName("capAllOpeningsButton")
        self.cap_all_button.setEnabled(False)
        self.cap_all_button.clicked.connect(self.cap_all_requested)

        buttons = QHBoxLayout()
        buttons.addWidget(self.detect_button)
        buttons.addWidget(self.cap_all_button)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.status_value)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    def set_surface_available(self, _surface: object) -> None:
        self.detect_button.setEnabled(True)

    def set_openings(self, openings: tuple[OpeningLoop, ...]) -> None:
        self.table.setRowCount(len(openings))
        for row, opening in enumerate(openings):
            centroid = ", ".join(f"{value:.4g}" for value in opening.centroid)
            values = (
                f"Opening {row + 1}",
                f"{opening.num_edges:,}",
                f"{opening.approximate_area:.6g}",
                centroid,
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))

        if openings:
            self.status_value.setText(f"{len(openings)} opening(s) detected")
        else:
            self.status_value.setText("No uncapped openings")
        self.cap_all_button.setEnabled(bool(openings))

    def clear(self) -> None:
        """Restore the no-surface opening state."""

        self.table.setRowCount(0)
        self.status_value.setText("Load a surface to detect openings")
        self.detect_button.setEnabled(False)
        self.cap_all_button.setEnabled(False)
