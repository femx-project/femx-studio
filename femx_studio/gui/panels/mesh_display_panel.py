"""Surface-mesh display controls shown in the property inspector."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)


class MeshDisplayPanel(QWidget):
    """Control the surface edge overlay without occupying viewer space."""

    edges_visible_changed = Signal(bool)
    edge_width_changed = Signal(float)

    def __init__(self,
                 parent: QWidget | None = None
        ) -> None:
        super().__init__(parent)
        self.setObjectName("meshDisplayPanel")

        title = QLabel("Display")
        title.setObjectName("panelTitle")

        self.edges_checkbox = QCheckBox("Show mesh edges")
        self.edges_checkbox.setObjectName("meshEdgesCheckBox")
        self.edges_checkbox.toggled.connect(self._edges_toggled)

        self.edge_width_spin = QDoubleSpinBox()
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

        options = QFormLayout()
        options.addRow("Edges", self.edges_checkbox)
        options.addRow("Line width", self.edge_width_spin)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addLayout(options)

    def set_edges_visible(self,
                          visible: bool
        ) -> None:
        """Mirror the View-menu action without emitting a second request."""

        with QSignalBlocker(self.edges_checkbox):
            self.edges_checkbox.setChecked(visible)
        self.edge_width_spin.setEnabled(visible)

    def _edges_toggled(self,
                       visible: bool
        ) -> None:
        self.edge_width_spin.setEnabled(visible)
        self.edges_visible_changed.emit(visible)
