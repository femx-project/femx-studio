"""Surface validation result panel."""

from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QLabel, QVBoxLayout, QWidget

from studio.processing import SurfaceValidationReport


class ValidationPanel(QWidget):
    """Present meshing-relevant topology checks in a compact form."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("validationPanel")

        title = QLabel("Validation")
        title.setObjectName("panelTitle")
        self.status_value = QLabel("No surface loaded")
        self.status_value.setObjectName("validationStatus")
        self.status_value.setWordWrap(True)

        self.components_value = QLabel("—")
        self.boundary_edges_value = QLabel("—")
        self.non_manifold_value = QLabel("—")
        self.orientation_value = QLabel("—")
        self.degenerate_value = QLabel("—")
        self.duplicate_value = QLabel("—")

        checks = QFormLayout()
        checks.addRow("Components", self.components_value)
        checks.addRow("Boundary edges", self.boundary_edges_value)
        checks.addRow("Non-manifold edges", self.non_manifold_value)
        checks.addRow("Orientation issues", self.orientation_value)
        checks.addRow("Degenerate triangles", self.degenerate_value)
        checks.addRow("Duplicate triangles", self.duplicate_value)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.status_value)
        layout.addSpacing(8)
        layout.addLayout(checks)

    def set_report(self, report: SurfaceValidationReport) -> None:
        if report.is_valid_for_meshing:
            status = "Ready for volume meshing"
        elif (
            report.num_non_manifold_edges
            or report.num_inconsistently_oriented_edges
            or report.num_degenerate_triangles
            or report.num_duplicate_triangles
        ):
            status = "Surface has errors"
        elif report.num_boundary_edges:
            status = "Open surface — detect and cap openings before meshing"
        elif report.num_connected_components != 1:
            status = "Multiple disconnected components"
        else:
            status = "Surface requires attention"

        self.status_value.setText(status)
        self.components_value.setText(str(report.num_connected_components))
        self.boundary_edges_value.setText(f"{report.num_boundary_edges:,}")
        self.non_manifold_value.setText(f"{report.num_non_manifold_edges:,}")
        self.orientation_value.setText(f"{report.num_inconsistently_oriented_edges:,}")
        self.degenerate_value.setText(f"{report.num_degenerate_triangles:,}")
        self.duplicate_value.setText(f"{report.num_duplicate_triangles:,}")

    def clear(self) -> None:
        """Restore the no-surface validation state."""

        self.status_value.setText("No surface loaded")
        for value in (
            self.components_value,
            self.boundary_edges_value,
            self.non_manifold_value,
            self.orientation_value,
            self.degenerate_value,
            self.duplicate_value,
        ):
            value.setText("—")
