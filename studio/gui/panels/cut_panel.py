"""Interactive plane-cut controls."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class CutPanel(QWidget):
    """Control the plane widget and commit or discard its preview."""

    start_requested = Signal()
    flip_requested = Signal()
    apply_requested = Signal()
    cancel_requested = Signal()
    select_all_requested = Signal()
    clear_selection_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("cutPanel")
        self._surface_available = False
        self._normal_side_selected = True
        self._candidate_count = 0
        self._selected_candidate_count = 0

        self.idle_widget = QWidget()
        self.idle_widget.setObjectName("cutIdleState")
        idle_layout = QVBoxLayout(self.idle_widget)
        idle_layout.setContentsMargins(0, 0, 0, 0)
        idle_layout.setSpacing(6)

        idle_title = QLabel("Geometry Tools")
        idle_title.setObjectName("panelTitle")

        self.status_value = QLabel("Load a surface to create a plane cut")
        self.status_value.setObjectName("cutStatus")
        self.status_value.setWordWrap(True)

        self.start_button = QPushButton("◇  Plane Cut")
        self.start_button.setObjectName("planeCutToolButton")
        self.start_button.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        self.start_button.setEnabled(False)
        self.start_button.clicked.connect(self.start_requested)
        idle_layout.addWidget(idle_title)
        idle_layout.addWidget(self.status_value)
        idle_layout.addWidget(self.start_button)

        self.editor_widget = QWidget()
        self.editor_widget.setObjectName("cutEditorState")
        editor_layout = QVBoxLayout(self.editor_widget)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(6)

        self.editor_status = QLabel(
            "Drag or rotate the plane, then click contours to toggle cuts"
        )
        self.editor_status.setObjectName("cutStatus")
        self.editor_status.setWordWrap(True)
        side_label = QLabel("Kept side")
        side_label.setObjectName("fieldLabel")

        self.normal_side_button = QPushButton("Normal")
        self.normal_side_button.setObjectName("normalCutSideButton")
        self.normal_side_button.setCheckable(True)
        self.normal_side_button.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        self.opposite_side_button = QPushButton("Opposite")
        self.opposite_side_button.setObjectName("oppositeCutSideButton")
        self.opposite_side_button.setCheckable(True)
        self.opposite_side_button.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        self.side_group = QButtonGroup(self)
        self.side_group.setExclusive(True)
        self.side_group.addButton(self.normal_side_button, 1)
        self.side_group.addButton(self.opposite_side_button, 0)
        self.side_group.idClicked.connect(self._side_selected)
        self.normal_side_button.setChecked(True)

        side_buttons = QHBoxLayout()
        side_buttons.setContentsMargins(0, 0, 0, 0)
        side_buttons.setSpacing(7)
        side_buttons.addWidget(self.normal_side_button)
        side_buttons.addWidget(self.opposite_side_button)
        side_buttons.addStretch(1)

        intersections_label = QLabel("Cut intersections")
        intersections_label.setObjectName("fieldLabel")
        self.intersections_status = QLabel(
            "Move the plane to find selectable intersections"
        )
        self.intersections_status.setObjectName("cutStatus")
        self.intersections_status.setWordWrap(True)
        self.select_all_button = QPushButton("Select all")
        self.select_all_button.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        self.select_all_button.clicked.connect(self.select_all_requested)
        self.clear_selection_button = QPushButton("Clear")
        self.clear_selection_button.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        self.clear_selection_button.clicked.connect(self.clear_selection_requested)
        selection_buttons = QHBoxLayout()
        selection_buttons.setContentsMargins(0, 0, 0, 0)
        selection_buttons.setSpacing(7)
        selection_buttons.addWidget(self.select_all_button)
        selection_buttons.addWidget(self.clear_selection_button)
        selection_buttons.addStretch(1)

        self.apply_button = QPushButton("Apply")
        self.apply_button.setObjectName("applyPlaneCutButton")
        self.apply_button.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        self.apply_button.clicked.connect(self.apply_requested)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("cancelPlaneCutButton")
        self.cancel_button.setSizePolicy(
            QSizePolicy.Policy.Maximum,
            QSizePolicy.Policy.Fixed,
        )
        self.cancel_button.clicked.connect(self.cancel_requested)

        action_buttons = QHBoxLayout()
        action_buttons.setContentsMargins(0, 0, 0, 0)
        action_buttons.setSpacing(7)
        action_buttons.addWidget(self.apply_button)
        action_buttons.addWidget(self.cancel_button)
        action_buttons.addStretch(1)

        editor_layout.addWidget(self.editor_status)
        editor_layout.addLayout(action_buttons)
        editor_layout.addWidget(side_label)
        editor_layout.addLayout(side_buttons)
        editor_layout.addWidget(intersections_label)
        editor_layout.addWidget(self.intersections_status)
        editor_layout.addLayout(selection_buttons)

        layout = QVBoxLayout(self)
        layout.addWidget(self.idle_widget)

    def set_surface_available(self, _surface: object) -> None:
        self._surface_available = True
        self.set_active(False)

    def clear(self) -> None:
        """Restore the no-surface plane-cut state."""

        self._surface_available = False
        self.set_cut_candidates(0, 0)
        self.set_active(False)

    def set_active(self, active: bool) -> None:
        self.start_button.setEnabled(self._surface_available and not active)
        if not active:
            self.status_value.setText(
                "Choose Plane Cut to create an interactive cutting plane"
                if self._surface_available
                else "Load a surface to create a plane cut"
            )
            return
        self._normal_side_selected = True
        self.normal_side_button.setChecked(True)
        self._update_candidate_controls()

    def set_cut_candidates(self, total: int, selected: int) -> None:
        """Show the number of plane intersections and selected cuts."""

        self._candidate_count = max(int(total), 0)
        self._selected_candidate_count = min(
            max(int(selected), 0), self._candidate_count
        )
        self._update_candidate_controls()

    def _update_candidate_controls(self) -> None:
        if self._candidate_count == 0:
            self.intersections_status.setText(
                "No selectable intersection at the current plane position"
            )
        else:
            self.intersections_status.setText(
                f"{self._selected_candidate_count} of "
                f"{self._candidate_count} selected; hover and click a contour "
                "in the 3D view"
            )
        self.apply_button.setEnabled(self._selected_candidate_count > 0)
        self.select_all_button.setEnabled(
            self._candidate_count > 0
            and self._selected_candidate_count < self._candidate_count
        )
        self.clear_selection_button.setEnabled(self._selected_candidate_count > 0)

    def _side_selected(self, button_id: int) -> None:
        normal_side = bool(button_id)
        if normal_side == self._normal_side_selected:
            return
        self._normal_side_selected = normal_side
        self.flip_requested.emit()
