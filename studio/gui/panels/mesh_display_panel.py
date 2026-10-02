"""Surface-mesh display controls shown in the property inspector."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from studio.gui.compact_spin_box import CompactDoubleSpinBox


class MeshDisplayPanel(QWidget):
    """Control surface and edge appearance without occupying viewer space."""

    surface_opacity_changed = Signal(float)
    edges_visible_changed = Signal(bool)
    edge_width_changed = Signal(float)
    edge_opacity_changed = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("meshDisplayPanel")

        title = QLabel("Display")
        title.setObjectName("panelTitle")

        self.edges_checkbox = QCheckBox("Show mesh edges")
        self.edges_checkbox.setObjectName("meshEdgesCheckBox")
        self.edges_checkbox.toggled.connect(self._edges_toggled)

        self.surface_opacity_spin = QSpinBox()
        self.surface_opacity_spin.setObjectName("surfaceOpacitySpin")
        self.surface_opacity_spin.setRange(0, 100)
        self.surface_opacity_spin.setSingleStep(5)
        self.surface_opacity_spin.setValue(100)
        self.surface_opacity_spin.setSuffix(" %")
        self.surface_opacity_spin.setToolTip(
            "Set the opacity of every selected workspace geometry"
        )
        self.surface_opacity_spin.valueChanged.connect(
            lambda value: self.surface_opacity_changed.emit(value / 100.0)
        )

        self.edge_width_spin = CompactDoubleSpinBox()
        self.edge_width_spin.setObjectName("meshEdgeWidthSpin")
        self.edge_width_spin.setDecimals(1)
        self.edge_width_spin.setRange(0.1, 5.0)
        self.edge_width_spin.setSingleStep(0.1)
        self.edge_width_spin.setValue(1.0)
        self.edge_width_spin.setSuffix(" px")
        self.edge_width_spin.setToolTip(
            "Use a thinner line when dense mesh edges overlap"
        )
        self.edge_width_spin.setEnabled(False)
        self.edge_width_spin.valueChanged.connect(self.edge_width_changed.emit)

        self.edge_opacity_spin = QSpinBox()
        self.edge_opacity_spin.setObjectName("meshEdgeOpacitySpin")
        self.edge_opacity_spin.setRange(0, 100)
        self.edge_opacity_spin.setSingleStep(5)
        self.edge_opacity_spin.setValue(60)
        self.edge_opacity_spin.setSuffix(" %")
        self.edge_opacity_spin.setToolTip(
            "Reduce opacity when dense black edges obscure the surface colors"
        )
        self.edge_opacity_spin.setEnabled(False)
        self.edge_opacity_spin.valueChanged.connect(
            lambda value: self.edge_opacity_changed.emit(value / 100.0)
        )

        options = QFormLayout()
        options.addRow("Opacity", self.surface_opacity_spin)
        options.addRow("Edges", self.edges_checkbox)
        options.addRow("Line width", self.edge_width_spin)
        options.addRow("Line opacity", self.edge_opacity_spin)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addLayout(options)

    def set_edges_visible(self, visible: bool) -> None:
        """Mirror the View-menu action without emitting a second request."""

        with QSignalBlocker(self.edges_checkbox):
            self.edges_checkbox.setChecked(visible)
        self.edge_width_spin.setEnabled(visible)
        self.edge_opacity_spin.setEnabled(visible)

    def set_surface_opacity(self, opacity: float) -> None:
        """Show a workspace opacity without emitting an edit request."""

        with QSignalBlocker(self.surface_opacity_spin):
            self.surface_opacity_spin.setValue(round(100.0 * opacity))

    def _edges_toggled(self, visible: bool) -> None:
        self.edge_width_spin.setEnabled(visible)
        self.edge_opacity_spin.setEnabled(visible)
        self.edges_visible_changed.emit(visible)
