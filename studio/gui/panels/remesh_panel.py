"""Whole-surface remeshing controls."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from studio.gui.compact_spin_box import CompactDoubleSpinBox
from studio.model import SurfaceModel
from studio.processing import (
    SurfaceRemeshError,
    SurfaceRemeshResult,
    estimate_surface_target_size,
)


class RemeshPanel(QWidget):
    """Choose a surface target size and remesh or undo the operation."""

    remesh_requested = Signal(object)
    undo_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("remeshPanel")
        self._surface_available = False
        self._busy = False
        self._undo_available = False

        title = QLabel("Surface Remesh")
        title.setObjectName("panelTitle")

        self.status_value = QLabel("Load a surface before remeshing")
        self.status_value.setObjectName("remeshStatus")
        self.status_value.setWordWrap(True)

        self.target_size_spin = CompactDoubleSpinBox()
        self.target_size_spin.setObjectName("surfaceTargetSizeSpin")
        self.target_size_spin.setDecimals(9)
        self.target_size_spin.setRange(0.0, 1.0e12)
        self.target_size_spin.setSpecialValueText("Automatic")
        self.target_size_spin.setValue(0.0)
        self.target_size_spin.setToolTip(
            "Preferred surface size. Gmsh's sizing field is limited to "
            "90% through 100% of this target."
        )

        options = QFormLayout()
        options.addRow("Target size", self.target_size_spin)

        self.remesh_button = QPushButton("Remesh Surface")
        self.remesh_button.setObjectName("remeshSurfaceButton")
        self.remesh_button.setEnabled(False)
        self.remesh_button.clicked.connect(self._request_remesh)

        self.undo_button = QPushButton("Undo Remesh")
        self.undo_button.setObjectName("undoRemeshButton")
        self.undo_button.setEnabled(False)
        self.undo_button.clicked.connect(self.undo_requested)

        buttons = QHBoxLayout()
        buttons.addWidget(self.remesh_button)
        buttons.addWidget(self.undo_button)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.status_value)
        layout.addLayout(options)
        layout.addLayout(buttons)

    @property
    def target_size(self) -> float | None:
        value = self.target_size_spin.value()
        return value if value > 0.0 else None

    def set_surface(self, surface: SurfaceModel) -> None:
        self.target_size_spin.setSuffix(f" {surface.length_unit}")
        try:
            estimate = estimate_surface_target_size(surface)
        except SurfaceRemeshError as error:
            self._surface_available = False
            self.status_value.setText(str(error))
            self._update_enabled()
            return
        self._surface_available = True
        self.target_size_spin.setSingleStep(estimate / 10.0)
        self.status_value.setText(
            f"Automatic uses current median edge size: "
            f"{estimate:.6g} {surface.length_unit}"
        )
        self._update_enabled()

    def clear(self) -> None:
        """Restore the no-surface remesh state."""

        self._surface_available = False
        self._undo_available = False
        self.target_size_spin.setSuffix("")
        self.status_value.setText("Load a surface before remeshing")
        self._update_enabled()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.target_size_spin.setEnabled(not busy)
        if busy:
            self.status_value.setText("Remeshing the complete surface…")
        self._update_enabled()

    def set_undo_available(self, available: bool) -> None:
        self._undo_available = available
        self._update_enabled()

    def set_result(self, result: SurfaceRemeshResult) -> None:
        self.status_value.setText(
            f"Remeshed {result.input_num_triangles:,} → "
            f"{result.output_num_triangles:,} triangles at "
            f"{result.target_size:.6g} {result.surface.length_unit}"
        )

    def set_error(self, message: str) -> None:
        self.status_value.setText(message)

    def _update_enabled(self) -> None:
        self.remesh_button.setEnabled(self._surface_available and not self._busy)
        self.undo_button.setEnabled(self._undo_available and not self._busy)

    def _request_remesh(self) -> None:
        if self.remesh_button.isEnabled():
            self.remesh_requested.emit(self.target_size)
