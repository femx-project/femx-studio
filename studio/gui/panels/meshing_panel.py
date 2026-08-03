"""Volume-mesh generation controls."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from studio.gui.compact_spin_box import CompactDoubleSpinBox
from studio.meshing import GmshMeshSummary
from studio.model import SurfaceModel
from studio.processing import SurfaceValidationReport


class MeshingPanel(QWidget):
    """Collect Gmsh options and show the latest generation result."""

    browse_requested = Signal()
    generate_requested = Signal(str, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("meshingPanel")
        self._ready_for_meshing = False
        self._busy = False

        title = QLabel("Volume Mesh")
        title.setObjectName("panelTitle")

        self.status_value = QLabel("Load and prepare a surface before meshing")
        self.status_value.setObjectName("meshingStatus")
        self.status_value.setWordWrap(True)

        self.output_edit = QLineEdit()
        self.output_edit.setObjectName("meshOutputPathEdit")
        self.output_edit.setPlaceholderText("Choose a .msh output file")
        self.output_edit.textChanged.connect(self._update_generate_enabled)

        self.browse_button = QPushButton("Browse…")
        self.browse_button.setObjectName("browseMeshOutputButton")
        self.browse_button.clicked.connect(self.browse_requested)

        output_layout = QHBoxLayout()
        output_layout.addWidget(self.output_edit, 1)
        output_layout.addWidget(self.browse_button)

        self.target_size_spin = CompactDoubleSpinBox()
        self.target_size_spin.setObjectName("meshTargetSizeSpin")
        self.target_size_spin.setDecimals(6)
        self.target_size_spin.setRange(0.0, 1.0e12)
        self.target_size_spin.setSpecialValueText("Automatic")
        self.target_size_spin.setValue(0.0)

        self.generate_button = QPushButton("Generate Mesh")
        self.generate_button.setObjectName("generateMeshButton")
        self.generate_button.setEnabled(False)
        self.generate_button.clicked.connect(self._request_generation)

        options = QFormLayout()
        options.addRow("Output", output_layout)
        options.addRow("Target size", self.target_size_spin)
        options.addRow("", self.generate_button)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.status_value)
        layout.addLayout(options)

    @property
    def output_path(self) -> str:
        return self.output_edit.text().strip()

    @property
    def target_size(self) -> float | None:
        value = self.target_size_spin.value()
        return value if value > 0.0 else None

    def set_source_path(self, source_path: str) -> None:
        self.set_output_path(str(Path(source_path).with_suffix(".msh")))

    def set_output_path(self, output_path: str) -> None:
        self.output_edit.setText(output_path)

    def set_surface(self, surface: SurfaceModel) -> None:
        self.target_size_spin.setSuffix(f" {surface.length_unit}")
        self._ready_for_meshing = False
        self.status_value.setText("Surface requires validation")
        self._update_generate_enabled()

    def clear(self) -> None:
        """Restore the no-surface volume-mesh state."""

        self._ready_for_meshing = False
        self.output_edit.clear()
        self.target_size_spin.setSuffix("")
        self.target_size_spin.setValue(0.0)
        self.status_value.setText("Load and prepare a surface before meshing")
        self._update_generate_enabled()

    def update_length_unit(self, surface: SurfaceModel) -> None:
        """Refresh unit-dependent controls without invalidating the mesh state."""

        self.target_size_spin.setSuffix(f" {surface.length_unit}")

    def set_validation(self, report: SurfaceValidationReport) -> None:
        self._ready_for_meshing = report.is_valid_for_meshing
        if self._ready_for_meshing:
            self.status_value.setText("Ready to generate a tetrahedral mesh")
        else:
            self.status_value.setText("Resolve surface validation issues first")
        self._update_generate_enabled()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.output_edit.setEnabled(not busy)
        self.browse_button.setEnabled(not busy)
        self.target_size_spin.setEnabled(not busy)
        if busy:
            self.status_value.setText("Generating volume mesh…")
        self._update_generate_enabled()

    def set_generated_summary(self, summary: GmshMeshSummary) -> None:
        self.status_value.setText(
            f"{summary.output_path.name}: "
            f"{summary.num_tetrahedra:,} tetrahedra and "
            f"{summary.num_nodes:,} nodes"
        )

    def restore_generated_summary(
        self,
        summary: GmshMeshSummary,
        target_size: float | None,
    ) -> None:
        """Restore the external mesh path and its generation option."""

        self.set_output_path(str(summary.output_path))
        self.target_size_spin.setValue(target_size or 0.0)
        self.set_generated_summary(summary)

    def set_error(self, message: str) -> None:
        self.status_value.setText(message)

    def _update_generate_enabled(self) -> None:
        self.generate_button.setEnabled(
            self._ready_for_meshing and bool(self.output_path) and not self._busy
        )

    def _request_generation(self) -> None:
        if self.generate_button.isEnabled():
            self.generate_requested.emit(self.output_path, self.target_size)
