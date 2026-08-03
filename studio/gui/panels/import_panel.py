"""Surface selection and imported-surface summary panel."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from studio.processing import SurfaceSummary


class ImportPanel(QWidget):
    """Collect import settings and present basic surface measurements."""

    browse_requested = Signal()
    import_requested = Signal(str, str)
    length_unit_changed = Signal(str)
    activate_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("importPanel")

        title = QLabel("Import Surface")
        title.setObjectName("panelTitle")

        self.path_edit = QLineEdit()
        self.path_edit.setObjectName("sourcePathEdit")
        self.path_edit.setPlaceholderText("Select an STL, PLY, or Gmsh MSH file")

        self.browse_button = QPushButton("Browse…")
        self.browse_button.setObjectName("browseButton")
        self.browse_button.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        self.browse_button.setMinimumWidth(82)
        self.browse_button.clicked.connect(self.browse_requested)

        path_layout = QHBoxLayout()
        path_layout.addWidget(self.path_edit, 1)
        path_layout.addWidget(self.browse_button)

        self.unit_combo = QComboBox()
        self.unit_combo.setObjectName("lengthUnitCombo")
        self.unit_combo.addItems(("mm", "cm", "m"))
        self.unit_combo.setCurrentText("m")
        self.unit_combo.setToolTip(
            "STL, PLY, and Gmsh MSH coordinates have no reliable built-in "
            "length unit. "
            "Choose how their stored coordinate values should be interpreted."
        )
        self.unit_combo.currentTextChanged.connect(self.length_unit_changed.emit)

        self.import_button = QPushButton("Load")
        self.import_button.setObjectName("importButton")
        self.import_button.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        self.import_button.setMinimumWidth(82)
        self.import_button.setEnabled(False)
        self.import_button.clicked.connect(self._request_import)
        self.path_edit.textChanged.connect(
            lambda text: self.import_button.setEnabled(bool(text.strip()))
        )

        controls = QFormLayout()
        controls.addRow("File", path_layout)
        self.coordinate_unit_label = QLabel("Coordinates")
        self.coordinate_unit_label.setObjectName("coordinateUnitLabel")
        coordinate_unit_layout = QHBoxLayout()
        coordinate_unit_layout.setSpacing(6)
        coordinate_unit_layout.addWidget(self.unit_combo, 1)
        coordinate_unit_layout.addWidget(self.import_button)
        controls.addRow(self.coordinate_unit_label, coordinate_unit_layout)

        self.points_value = QLabel("—")
        self.points_value.setObjectName("pointsValue")
        self.triangles_value = QLabel("—")
        self.triangles_value.setObjectName("trianglesValue")
        self.dimensions_value = QLabel("—")
        self.dimensions_value.setObjectName("dimensionsValue")
        self.area_value = QLabel("—")
        self.area_value.setObjectName("areaValue")

        summary = QFormLayout()
        summary.addRow("Points", self.points_value)
        summary.addRow("Triangles", self.triangles_value)
        summary.addRow("Dimensions", self.dimensions_value)
        summary.addRow("Surface area", self.area_value)

        self.activate_button = QPushButton("Set as Active")
        self.activate_button.setObjectName("setActiveGeometryButton")
        self.activate_button.setToolTip(
            "Use the selected Geometry history entry for subsequent operations"
        )
        self.activate_button.setEnabled(False)
        self.activate_button.clicked.connect(self.activate_requested)
        activation_layout = QHBoxLayout()
        activation_layout.addStretch(1)
        activation_layout.addWidget(self.activate_button)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addLayout(controls)
        layout.addSpacing(8)
        layout.addLayout(summary)
        layout.addSpacing(8)
        layout.addLayout(activation_layout)

    @property
    def length_unit(self) -> str:
        return self.unit_combo.currentText()

    def set_source_path(self, path: str) -> None:
        self.path_edit.setText(path)

    def set_summary(self, summary: SurfaceSummary) -> None:
        unit = summary.length_unit
        self.unit_combo.setCurrentText(unit)
        dimensions = " × ".join(f"{value:.6g}" for value in summary.dimensions)
        self.points_value.setText(f"{summary.num_points:,}")
        self.triangles_value.setText(f"{summary.num_triangles:,}")
        self.dimensions_value.setText(f"{dimensions} {unit}")
        self.area_value.setText(f"{summary.surface_area:.6g} {unit}²")

    def set_activation_available(self, available: bool) -> None:
        self.activate_button.setEnabled(bool(available))

    def clear(self) -> None:
        """Restore the no-source state after deleting Geometry Source."""

        self.path_edit.clear()
        for value in (
            self.points_value,
            self.triangles_value,
            self.dimensions_value,
            self.area_value,
        ):
            value.setText("—")
        self.activate_button.setEnabled(False)

    def _request_import(self) -> None:
        path = self.path_edit.text().strip()
        if path:
            self.import_requested.emit(path, self.length_unit)
