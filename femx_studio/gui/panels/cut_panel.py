"""Interactive plane-cut controls."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class CutPanel(QWidget):
    """Control the plane widget and commit or discard its preview."""

    start_requested = Signal()
    flip_requested = Signal()
    apply_requested = Signal()
    cancel_requested = Signal()
    undo_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("cutPanel")
        self._undo_available = False

        title = QLabel("Plane Cut")
        title.setObjectName("panelTitle")

        self.status_value = QLabel("Load a surface to create a plane cut")
        self.status_value.setObjectName("cutStatus")
        self.status_value.setWordWrap(True)

        self.start_button = QPushButton("Start Plane Cut")
        self.start_button.setObjectName("startPlaneCutButton")
        self.start_button.setEnabled(False)
        self.start_button.clicked.connect(self.start_requested)

        self.undo_button = QPushButton("Undo Cut")
        self.undo_button.setObjectName("undoPlaneCutButton")
        self.undo_button.setEnabled(False)
        self.undo_button.clicked.connect(self.undo_requested)

        start_buttons = QHBoxLayout()
        start_buttons.addWidget(self.start_button)
        start_buttons.addWidget(self.undo_button)

        self.flip_button = QPushButton("Flip Kept Side")
        self.flip_button.setObjectName("flipPlaneCutButton")
        self.flip_button.setEnabled(False)
        self.flip_button.clicked.connect(self.flip_requested)

        self.apply_button = QPushButton("Apply Cut")
        self.apply_button.setObjectName("applyPlaneCutButton")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self.apply_requested)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("cancelPlaneCutButton")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_requested)

        edit_buttons = QHBoxLayout()
        edit_buttons.addWidget(self.flip_button)
        edit_buttons.addWidget(self.apply_button)
        edit_buttons.addWidget(self.cancel_button)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.status_value)
        layout.addLayout(start_buttons)
        layout.addLayout(edit_buttons)

    def set_surface_available(self, _surface: object) -> None:
        self.set_active(False)
        self.status_value.setText("Start a cut, then drag or rotate the plane")

    def set_active(self, active: bool) -> None:
        self.start_button.setEnabled(not active)
        self.flip_button.setEnabled(active)
        self.apply_button.setEnabled(active)
        self.cancel_button.setEnabled(active)
        self.undo_button.setEnabled(self._undo_available and not active)
        if active:
            self.status_value.setText(
                "Drag the plane in the 3D view; the visible side will be kept"
            )
        else:
            self.status_value.setText("Start a cut, then drag or rotate the plane")

    def set_undo_available(self, available: bool) -> None:
        self._undo_available = available
        if not self.apply_button.isEnabled():
            self.undo_button.setEnabled(available)
