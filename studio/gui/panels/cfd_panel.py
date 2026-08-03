"""Forward-CFD setup and execution controls."""

from __future__ import annotations

import math
from enum import StrEnum
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSize, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from studio.gui.compact_spin_box import CompactDoubleSpinBox
from studio.meshing import GmshMeshSummary
from studio.model import (
    CfdBoundaryCondition,
    CfdBoundaryConditionKind,
    CfdMetricsError,
    CfdSetup,
    SolverOption,
    SurfaceModel,
    estimate_cfd_flow_metrics,
)
from studio.project import CfdResultViewState


def _positive_spin(
    object_name: str, value: float, decimals: int = 8
) -> CompactDoubleSpinBox:
    spin = CompactDoubleSpinBox()
    spin.setObjectName(object_name)
    spin.setDecimals(decimals)
    spin.setRange(1.0e-12, 1.0e12)
    spin.setValue(value)
    return spin


class CfdPanelPage(StrEnum):
    """Focused property pages within one forward-CFD case."""

    SETUP = "setup"
    BOUNDARIES = "boundaries"
    SOLVER = "solver"
    RUN = "run"
    RESULTS = "results"


def _page(description: str) -> tuple[QWidget, QVBoxLayout]:
    page = QWidget()
    page.setProperty("cfdPage", True)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    introduction = QLabel(description)
    introduction.setObjectName("cfdPageDescription")
    introduction.setWordWrap(True)
    layout.addWidget(introduction)
    return page, layout


def _card(title: str) -> tuple[QWidget, QVBoxLayout]:
    card = QWidget()
    card.setProperty("cfdCard", True)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(8, 7, 8, 8)
    layout.setSpacing(6)
    heading = QLabel(title)
    heading.setObjectName("cfdSectionTitle")
    layout.addWidget(heading)
    return card, layout


class _SolverOptionsEditor(QWidget):
    """Edit one backend's solver options as explicit name/value rows."""

    options_changed = Signal()

    def __init__(self, object_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.table = QTableWidget(0, 2)
        self.table.setObjectName(f"{object_name}Table")
        self.table.setHorizontalHeaderLabels(("Option name", "Value"))
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setMinimumHeight(128)
        self.table.itemChanged.connect(self.options_changed)

        self.add_button = QPushButton("Add option")
        self.add_button.setObjectName(f"{object_name}AddButton")
        self.add_button.clicked.connect(self._add_empty_option)
        self.remove_button = QPushButton("Remove")
        self.remove_button.setObjectName(f"{object_name}RemoveButton")
        self.remove_button.clicked.connect(self._remove_selected_options)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.remove_button)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        layout.addWidget(self.table)
        layout.addLayout(buttons)

    @property
    def options(self) -> tuple[SolverOption, ...]:
        options: list[SolverOption] = []
        for row in range(self.table.rowCount()):
            name_item = self.table.item(row, 0)
            value_item = self.table.item(row, 1)
            name = name_item.text() if name_item is not None else ""
            if not name.strip():
                continue
            try:
                options.append(
                    SolverOption(
                        name,
                        value_item.text() if value_item is not None else "",
                    )
                )
            except ValueError:
                continue
        return tuple(options)

    def set_options(self, options: tuple[SolverOption, ...]) -> None:
        with QSignalBlocker(self.table):
            self.table.setRowCount(0)
            for option in options:
                self._append_option(option.name, option.value)

    def set_editable(self, editable: bool) -> None:
        self.table.setEnabled(editable)
        self.add_button.setEnabled(editable)
        self.remove_button.setEnabled(editable)

    def _append_option(self, name: str, value: str) -> int:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(name))
        self.table.setItem(row, 1, QTableWidgetItem(value))
        return row

    def _add_empty_option(self) -> None:
        with QSignalBlocker(self.table):
            row = self._append_option("", "")
        self.table.setCurrentCell(row, 0)
        self.table.editItem(self.table.item(row, 0))

    def _remove_selected_options(self) -> None:
        rows = sorted(
            {index.row() for index in self.table.selectionModel().selectedRows()},
            reverse=True,
        )
        if not rows and self.table.currentRow() >= 0:
            rows = [self.table.currentRow()]
        if not rows:
            return
        with QSignalBlocker(self.table):
            for row in rows:
                self.table.removeRow(row)
        self.options_changed.emit()


class CfdPanel(QWidget):
    """Collect one forward case and expose run/cancel requests."""

    browse_requested = Signal()
    run_requested = Signal()
    cancel_requested = Signal()
    velocity_component_changed = Signal(str)
    color_range_changed = Signal(bool, float, float)
    slice_changed = Signal(bool, str, float)
    slice_context_visibility_changed = Signal(bool)
    slice_position_changed = Signal(float)
    slice_smoothing_changed = Signal(bool)
    slice_widget_visibility_changed = Signal(bool)
    time_step_changed = Signal(int)
    setup_changed = Signal(object)
    boundary_selected = Signal(object)
    runtime_settings_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("cfdPanel")
        self._surface: SurfaceModel | None = None
        self._mesh: GmshMeshSummary | None = None
        self._busy = False
        self._result_available = False
        self._result_times: tuple[float, ...] = ()
        self._runtime_available = False
        self._runtime_detail = "Not detected"
        self._updating_setup = False
        self._setup = CfdSetup()
        self._condition_widgets: dict[
            int,
            tuple[QComboBox, CompactDoubleSpinBox, QComboBox],
        ] = {}

        self.status_value = QLabel("Generate a volume mesh before configuring CFD")
        self.status_value.setObjectName("cfdStatus")
        self.status_value.setWordWrap(True)

        self.boundary_value = QLabel("No boundary tags loaded")
        self.boundary_value.setObjectName("cfdBoundarySummary")
        self.boundary_value.setWordWrap(True)

        self.job_edit = QLineEdit()
        self.job_edit.setObjectName("cfdJobPathEdit")
        self.job_edit.setPlaceholderText("Choose a CFD job directory")
        self.job_edit.textChanged.connect(self._update_run_enabled)
        self.browse_button = QPushButton("Browse…")
        self.browse_button.setObjectName("browseCfdJobButton")
        self.browse_button.clicked.connect(self.browse_requested)
        job_layout = QHBoxLayout()
        job_layout.setContentsMargins(0, 0, 0, 0)
        job_layout.addWidget(self.job_edit, 1)
        job_layout.addWidget(self.browse_button)

        self.density_spin = _positive_spin("cfdDensitySpin", 1050.0, 4)
        self.density_spin.setSuffix(" kg/m³")
        self.viscosity_spin = _positive_spin("cfdViscositySpin", 0.0035, 8)
        self.viscosity_spin.setSuffix(" Pa·s")
        self.time_step_spin = _positive_spin("cfdTimeStepSpin", 0.001, 8)
        self.time_step_spin.setSuffix(" s")
        self.end_time_spin = _positive_spin("cfdEndTimeSpin", 0.1, 6)
        self.end_time_spin.setSuffix(" s")
        self.process_count_spin = QSpinBox()
        self.process_count_spin.setObjectName("cfdParallelProcessesSpin")
        self.process_count_spin.setRange(1, 256)
        self.process_count_spin.setValue(1)
        self.process_count_spin.setToolTip("Number of MPI processes used by PETSc")

        self.backend_combo = QComboBox()
        self.backend_combo.setObjectName("cfdSolverBackendCombo")
        self.backend_combo.addItem("PETSc", "petsc")
        self.backend_combo.addItem("ReSolve", "resolve-cuda")

        defaults = CfdSetup()
        self.petsc_options_editor = _SolverOptionsEditor("cfdPetscOptionsEditor")
        self.petsc_options_editor.set_options(defaults.petsc_options)
        self.resolve_options_editor = _SolverOptionsEditor("cfdResolveOptionsEditor")
        self.resolve_options_editor.set_options(defaults.resolve_options)

        petsc_options_page = QWidget()
        petsc_options_layout = QVBoxLayout(petsc_options_page)
        petsc_options_layout.setContentsMargins(0, 0, 0, 0)
        petsc_parallel_form = QFormLayout()
        petsc_parallel_form.setContentsMargins(0, 0, 0, 0)
        petsc_parallel_form.addRow("MPI processes", self.process_count_spin)
        petsc_options_layout.addLayout(petsc_parallel_form)
        petsc_options_layout.addWidget(self.petsc_options_editor)

        resolve_options_page = QWidget()
        resolve_options_layout = QVBoxLayout(resolve_options_page)
        resolve_options_layout.setContentsMargins(0, 0, 0, 0)
        resolve_gpu_note = QLabel("ReSolve runs with its GPU backend.")
        resolve_gpu_note.setObjectName("cfdResolveGpuNote")
        resolve_options_layout.addWidget(resolve_gpu_note)
        resolve_options_layout.addWidget(self.resolve_options_editor)

        self.solver_options_stack = QStackedWidget()
        self.solver_options_stack.setObjectName("cfdSolverOptionsStack")
        self.solver_options_stack.addWidget(petsc_options_page)
        self.solver_options_stack.addWidget(resolve_options_page)

        self.advanced_button = QToolButton()
        self.advanced_button.setObjectName("cfdAdvancedSettingsButton")
        self.advanced_button.setText("Detailed solver options")
        self.advanced_button.setCheckable(True)
        self.advanced_button.setArrowType(Qt.ArrowType.RightArrow)
        self.advanced_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.advanced_button.toggled.connect(self._toggle_advanced_settings)

        self.advanced_widget = QWidget()
        self.advanced_widget.setObjectName("cfdAdvancedSettings")
        advanced_layout = QVBoxLayout(self.advanced_widget)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.addWidget(self.solver_options_stack)
        self.advanced_widget.setVisible(False)

        self.boundary_table = QTableWidget(0, 4)
        self.boundary_table.setObjectName("cfdBoundaryConditionsTable")
        self.boundary_table.setHorizontalHeaderLabels(
            ("Boundary tag", "Condition", "Value", "Profile")
        )
        self.boundary_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.boundary_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.boundary_table.verticalHeader().setVisible(False)
        self.boundary_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.boundary_table.itemSelectionChanged.connect(self._emit_boundary_selection)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("cfdProgressBar")
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)

        self.velocity_component_combo = QComboBox()
        self.velocity_component_combo.setObjectName("cfdVelocityComponentCombo")
        self.velocity_component_combo.addItem("Magnitude", "magnitude")
        self.velocity_component_combo.addItem("X component", "x")
        self.velocity_component_combo.addItem("Y component", "y")
        self.velocity_component_combo.addItem("Z component", "z")
        self.velocity_component_combo.currentIndexChanged.connect(
            self._emit_velocity_component
        )

        self.fixed_color_range_checkbox = QCheckBox("Fixed range")
        self.fixed_color_range_checkbox.setObjectName("cfdFixedColorRangeCheckBox")
        self.fixed_color_range_checkbox.setToolTip(
            "Keep the selected color range while changing time or component"
        )
        self.fixed_color_range_checkbox.toggled.connect(
            self._update_color_range_controls
        )
        self.fixed_color_range_checkbox.toggled.connect(self._emit_color_range)
        self.color_range_minimum_spin = CompactDoubleSpinBox()
        self.color_range_minimum_spin.setObjectName("cfdColorRangeMinimumSpin")
        self.color_range_minimum_spin.setDecimals(8)
        self.color_range_minimum_spin.setRange(-1.0e12, 1.0e12)
        self.color_range_minimum_spin.setValue(0.0)
        self.color_range_minimum_spin.valueChanged.connect(self._emit_color_range)
        self.color_range_maximum_spin = CompactDoubleSpinBox()
        self.color_range_maximum_spin.setObjectName("cfdColorRangeMaximumSpin")
        self.color_range_maximum_spin.setDecimals(8)
        self.color_range_maximum_spin.setRange(-1.0e12, 1.0e12)
        self.color_range_maximum_spin.setValue(1.0)
        self.color_range_maximum_spin.valueChanged.connect(self._emit_color_range)
        color_range_layout = QFormLayout()
        color_range_layout.setContentsMargins(0, 0, 0, 0)
        color_range_layout.setHorizontalSpacing(5)
        color_range_layout.setVerticalSpacing(3)
        color_range_layout.addRow("Min", self.color_range_minimum_spin)
        color_range_layout.addRow("Max", self.color_range_maximum_spin)

        self.slice_checkbox = QCheckBox("Show interactive slice")
        self.slice_checkbox.setObjectName("cfdSliceCheckBox")
        self.slice_checkbox.toggled.connect(self._update_slice_controls)
        self.slice_checkbox.toggled.connect(self._emit_slice)

        self.slice_widget_checkbox = QCheckBox("Show slicer handle")
        self.slice_widget_checkbox.setObjectName("cfdSliceWidgetCheckBox")
        self.slice_widget_checkbox.setChecked(True)
        self.slice_widget_checkbox.setToolTip(
            "Hide the interactive plane handle without hiding the slice"
        )
        self.slice_widget_checkbox.toggled.connect(self.slice_widget_visibility_changed)

        self.slice_smooth_checkbox = QCheckBox("Smooth")
        self.slice_smooth_checkbox.setObjectName("cfdSliceSmoothCheckBox")
        self.slice_smooth_checkbox.setChecked(True)
        self.slice_smooth_checkbox.setToolTip(
            "Resample only the current slice on a regular 2D grid"
        )
        self.slice_smooth_checkbox.toggled.connect(self.slice_smoothing_changed)

        self.slice_context_checkbox = QCheckBox("Show original shape")
        self.slice_context_checkbox.setObjectName("cfdSliceContextCheckBox")
        self.slice_context_checkbox.setChecked(True)
        self.slice_context_checkbox.setToolTip(
            "Show the original volume as a translucent outline around the slice"
        )
        self.slice_context_checkbox.toggled.connect(
            self.slice_context_visibility_changed
        )

        self.slice_axis_combo = QComboBox()
        self.slice_axis_combo.setObjectName("cfdSliceAxisCombo")
        self.slice_axis_combo.addItems(("X", "Y", "Z"))
        self.slice_axis_combo.currentIndexChanged.connect(self._emit_slice)

        self.slice_position_slider = QSlider(Qt.Orientation.Horizontal)
        self.slice_position_slider.setObjectName("cfdSlicePositionSlider")
        self.slice_position_slider.setRange(0, 100)
        self.slice_position_slider.setValue(50)
        self.slice_position_slider.valueChanged.connect(
            self._update_slice_position_label
        )
        self.slice_position_slider.valueChanged.connect(self._emit_slice_position)
        self.slice_position_label = QLabel("50%")
        self.slice_position_label.setObjectName("cfdSlicePositionValue")
        slice_position_layout = QHBoxLayout()
        slice_position_layout.setContentsMargins(0, 0, 0, 0)
        slice_position_layout.addWidget(self.slice_position_slider, 1)
        slice_position_layout.addWidget(self.slice_position_label)

        self.slice_help_label = QLabel(
            "Drag the plane in the 3D view to move or rotate it."
        )
        self.slice_help_label.setObjectName("cfdSliceHelp")
        self.slice_help_label.setWordWrap(True)
        self.legend_help_label = QLabel(
            "Drag the color legend to move it; drag an edge to resize it."
        )
        self.legend_help_label.setObjectName("cfdLegendHelp")
        self.legend_help_label.setWordWrap(True)

        self.result_time_label = QLabel("No saved time steps")
        self.result_time_label.setObjectName("cfdResultTimeValue")
        self.result_time_slider = QSlider(Qt.Orientation.Horizontal)
        self.result_time_slider.setObjectName("cfdResultTimeSlider")
        self.result_time_slider.setRange(0, 0)
        self.result_time_slider.valueChanged.connect(self._select_result_time)
        self.previous_time_button = QToolButton()
        self.previous_time_button.setObjectName("cfdPreviousTimeButton")
        self.previous_time_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MediaSkipBackward)
        )
        self.previous_time_button.setToolTip("Previous saved time step")
        self.previous_time_button.clicked.connect(lambda: self._step_result_time(-1))
        self.play_time_button = QToolButton()
        self.play_time_button.setObjectName("cfdPlayTimeButton")
        self.play_time_button.setToolTip("Play the saved time steps")
        self.play_time_button.clicked.connect(self._toggle_result_playback)
        self.next_time_button = QToolButton()
        self.next_time_button.setObjectName("cfdNextTimeButton")
        self.next_time_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MediaSkipForward)
        )
        self.next_time_button.setToolTip("Next saved time step")
        self.next_time_button.clicked.connect(lambda: self._step_result_time(1))
        for button in (
            self.previous_time_button,
            self.play_time_button,
            self.next_time_button,
        ):
            button.setIconSize(QSize(14, 14))
            button.setFixedSize(28, 25)
        time_buttons_layout = QHBoxLayout()
        time_buttons_layout.setContentsMargins(0, 0, 0, 0)
        time_buttons_layout.setSpacing(4)
        time_buttons_layout.addStretch(1)
        time_buttons_layout.addWidget(self.previous_time_button)
        time_buttons_layout.addWidget(self.play_time_button)
        time_buttons_layout.addWidget(self.next_time_button)
        time_buttons_layout.addStretch(1)
        self.result_playback_timer = QTimer(self)
        self.result_playback_timer.setInterval(250)
        self.result_playback_timer.timeout.connect(self._advance_result_playback)
        self._set_playback_icon(False)

        result_form = QFormLayout()
        result_form.addRow("Velocity", self.velocity_component_combo)
        result_form.addRow("Color range", self.fixed_color_range_checkbox)
        result_form.addRow("", color_range_layout)
        result_form.addRow("Slice", self.slice_checkbox)
        result_form.addRow("Rendering", self.slice_smooth_checkbox)
        result_form.addRow("Slicer", self.slice_widget_checkbox)
        result_form.addRow("Context", self.slice_context_checkbox)
        self.slice_axis_field_label = QLabel("Axis")
        self.slice_position_field_label = QLabel("Position")
        result_form.addRow(self.slice_axis_field_label, self.slice_axis_combo)
        result_form.addRow(self.slice_position_field_label, slice_position_layout)
        result_form.addRow("", self.slice_help_label)
        result_form.addRow("", self.legend_help_label)

        self.result_status_value = QLabel("Run CFD to load a flow result")
        self.result_status_value.setObjectName("cfdResultStatus")
        self.result_status_value.setWordWrap(True)

        self.run_button = QPushButton("Run CFD")
        self.run_button.setObjectName("runCfdButton")
        self.run_button.setEnabled(False)
        self.run_button.clicked.connect(self.run_requested)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("cancelCfdButton")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_requested)
        button_layout = QHBoxLayout()
        button_layout.addStretch(1)
        button_layout.addWidget(self.cancel_button)
        button_layout.addWidget(self.run_button)

        self.page_stack = QStackedWidget()
        self.page_stack.setObjectName("cfdPageStack")
        self.page_widgets: dict[CfdPanelPage, QWidget] = {}
        self._readiness_titles = {
            "mesh": "Volume mesh",
            "setup": "Physics",
            "boundaries": "Boundary conditions",
            "solver": "Solver settings",
            "runtime": "CFD runtime",
        }

        setup_page, setup_layout = _page(
            "Define the fluid properties and physical simulation time."
        )
        fluid_card, fluid_layout = _card("Fluid Properties")
        fluid_form = QFormLayout()
        fluid_form.setContentsMargins(0, 0, 0, 0)
        fluid_form.addRow("Density", self.density_spin)
        fluid_form.addRow("Dynamic viscosity", self.viscosity_spin)
        fluid_layout.addLayout(fluid_form)
        time_card, time_layout = _card("Time Control")
        time_form = QFormLayout()
        time_form.setContentsMargins(0, 0, 0, 0)
        time_form.addRow("Time step", self.time_step_spin)
        time_form.addRow("End time", self.end_time_spin)
        time_layout.addLayout(time_form)
        setup_layout.addWidget(fluid_card)
        setup_layout.addWidget(time_card)
        setup_layout.addStretch(1)

        boundaries_page, boundaries_layout = _page(
            "Assign a CFD condition to each geometric boundary tag. Selecting "
            "a row highlights that boundary in the 3D view."
        )
        boundaries_card, boundaries_card_layout = _card("Boundary Conditions")
        boundaries_card_layout.addWidget(self.boundary_value)
        boundaries_card_layout.addWidget(self.boundary_table, 1)
        boundaries_layout.addWidget(boundaries_card, 1)

        solver_page, solver_layout = _page(
            "Choose PETSc for MPI-parallel execution or ReSolve for GPU "
            "execution, then tune that solver's named options if needed."
        )
        backend_card, backend_layout = _card("Solver")
        backend_form = QFormLayout()
        backend_form.setContentsMargins(0, 0, 0, 0)
        backend_form.addRow("Solver", self.backend_combo)
        backend_layout.addLayout(backend_form)
        backend_note = QLabel(
            "PETSc uses the selected MPI process count. ReSolve uses the GPU "
            "backend and runs as one process."
        )
        backend_note.setObjectName("cfdCardDescription")
        backend_note.setWordWrap(True)
        backend_layout.addWidget(backend_note)
        backend_layout.addWidget(self.advanced_button)
        backend_layout.addWidget(self.advanced_widget)
        solver_layout.addWidget(backend_card)
        solver_layout.addStretch(1)

        run_page, run_layout = _page(
            "Review case readiness, choose an output directory, and run the "
            "solver as a separate process."
        )
        readiness_card, readiness_layout = _card("Run Readiness")
        self.readiness_labels: dict[str, QLabel] = {}
        for key, text in (
            ("mesh", "Volume mesh"),
            ("setup", "Physics"),
            ("boundaries", "Boundary conditions"),
            ("solver", "Solver settings"),
            ("runtime", "CFD runtime"),
        ):
            label = QLabel(f"○ {text}")
            label.setProperty("readiness", "pending")
            label.setWordWrap(True)
            readiness_layout.addWidget(label)
            self.readiness_labels[key] = label
        self.runtime_settings_button = QPushButton("Runtime settings…")
        self.runtime_settings_button.setObjectName("cfdRuntimeSettingsButton")
        self.runtime_settings_button.clicked.connect(
            self.runtime_settings_requested.emit
        )
        readiness_layout.addWidget(self.runtime_settings_button)

        metrics_card, metrics_layout = _card("Estimated Flow Metrics")
        metrics_form = QFormLayout()
        metrics_form.setContentsMargins(0, 0, 0, 0)
        self.reynolds_number_value = QLabel("—")
        self.reynolds_number_value.setObjectName("cfdEstimatedReynoldsNumber")
        self.estimated_cfl_value = QLabel("—")
        self.estimated_cfl_value.setObjectName("cfdEstimatedMaximumCfl")
        self.hydraulic_diameter_value = QLabel("—")
        self.hydraulic_diameter_value.setObjectName("cfdHydraulicDiameter")
        self.minimum_edge_value = QLabel("—")
        self.minimum_edge_value.setObjectName("cfdMinimumMeshEdge")
        self.estimated_mean_velocity_value = QLabel("—")
        self.estimated_mean_velocity_value.setObjectName("cfdEstimatedMeanVelocity")
        self.recommended_time_step_value = QLabel("—")
        self.recommended_time_step_value.setObjectName("cfdRecommendedTimeStep")
        metrics_form.addRow("Reynolds number", self.reynolds_number_value)
        metrics_form.addRow("Estimated max CFL", self.estimated_cfl_value)
        metrics_form.addRow("Hydraulic diameter", self.hydraulic_diameter_value)
        metrics_form.addRow("Minimum mesh edge", self.minimum_edge_value)
        metrics_form.addRow(
            "Estimated mean velocity",
            self.estimated_mean_velocity_value,
        )
        metrics_form.addRow(
            "Recommended Δt (CFL ≤ 1)",
            self.recommended_time_step_value,
        )
        metrics_layout.addLayout(metrics_form)
        self.flow_metrics_note = QLabel(
            "Available after generating or importing a volume mesh and "
            "configuring one positive velocity boundary."
        )
        self.flow_metrics_note.setObjectName("cfdFlowMetricsNote")
        self.flow_metrics_note.setProperty("metricState", "pending")
        self.flow_metrics_note.setWordWrap(True)
        metrics_layout.addWidget(self.flow_metrics_note)

        run_card, run_card_layout = _card("Execution")
        run_form = QFormLayout()
        run_form.setContentsMargins(0, 0, 0, 0)
        run_form.addRow("Job directory", job_layout)
        run_card_layout.addLayout(run_form)
        run_card_layout.addWidget(self.status_value)
        run_card_layout.addWidget(self.progress_bar)
        run_card_layout.addLayout(button_layout)
        run_layout.addWidget(readiness_card)
        run_layout.addWidget(metrics_card)
        run_layout.addWidget(run_card)
        run_layout.addStretch(1)

        results_page, results_layout = _page(
            "Inspect the computed velocity field and interactively reveal the "
            "interior with a movable slice plane."
        )
        timeline_card, timeline_layout = _card("Time Series")
        timeline_layout.addWidget(self.result_status_value)
        timeline_layout.addWidget(self.result_time_label)
        timeline_layout.addWidget(self.result_time_slider)
        timeline_layout.addLayout(time_buttons_layout)
        display_card, display_layout = _card("Flow Display")
        display_layout.addLayout(result_form)
        results_layout.addWidget(timeline_card)
        results_layout.addWidget(display_card)
        results_layout.addStretch(1)

        for page, widget in (
            (CfdPanelPage.SETUP, setup_page),
            (CfdPanelPage.BOUNDARIES, boundaries_page),
            (CfdPanelPage.SOLVER, solver_page),
            (CfdPanelPage.RUN, run_page),
            (CfdPanelPage.RESULTS, results_page),
        ):
            widget.setObjectName(f"cfd{page.value.title()}Page")
            self.page_widgets[page] = widget
            self.page_stack.addWidget(widget)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.page_stack)
        for control in (
            self.density_spin,
            self.viscosity_spin,
            self.time_step_spin,
            self.end_time_spin,
            self.process_count_spin,
        ):
            control.valueChanged.connect(self._emit_setup)
        self.backend_combo.currentIndexChanged.connect(self._update_backend_controls)
        self.backend_combo.currentIndexChanged.connect(self._emit_setup)
        self.petsc_options_editor.options_changed.connect(self._emit_setup)
        self.resolve_options_editor.options_changed.connect(self._emit_setup)
        self._update_backend_controls()
        self._update_result_controls()
        self._update_estimated_metrics()
        self._update_run_checklist()

    @property
    def job_directory(self) -> str:
        return self.job_edit.text().strip()

    @property
    def current_page(self) -> CfdPanelPage:
        widget = self.page_stack.currentWidget()
        return next(
            page for page, candidate in self.page_widgets.items() if candidate is widget
        )

    def set_page(self, page: CfdPanelPage | str) -> None:
        selected = CfdPanelPage(page)
        self.page_stack.setCurrentWidget(self.page_widgets[selected])

    @property
    def mesh_summary(self) -> GmshMeshSummary | None:
        return self._mesh

    @property
    def velocity_component(self) -> str:
        return str(self.velocity_component_combo.currentData())

    @property
    def slice_axis(self) -> str:
        return self.slice_axis_combo.currentText().lower()

    @property
    def slice_position(self) -> float:
        return self.slice_position_slider.value() / 100.0

    @property
    def options(self) -> CfdSetup:
        return self.setup

    @property
    def setup(self) -> CfdSetup:
        conditions = tuple(
            self._condition_from_widgets(boundary_id)
            for boundary_id in sorted(self._condition_widgets)
        )
        return CfdSetup(
            density=self.density_spin.value(),
            dynamic_viscosity=self.viscosity_spin.value(),
            time_step=self.time_step_spin.value(),
            end_time=self.end_time_spin.value(),
            solver_backend=str(self.backend_combo.currentData()),
            mpi_processes=self.process_count_spin.value(),
            petsc_options=self.petsc_options_editor.options,
            resolve_options=self.resolve_options_editor.options,
            boundary_conditions=conditions,
        )

    def set_source_path(self, source_path: str) -> None:
        source = Path(source_path)
        self.job_edit.setText(str(source.with_name(f"{source.stem}-cfd")))

    def set_surface(self, surface: SurfaceModel) -> None:
        self._surface = surface
        self._mesh = None
        self.set_result_available(False)
        self._setup = self._setup.for_boundary_ids(surface.boundaries)
        self._rebuild_boundary_table()
        self._setup = self.setup
        self._update_estimated_metrics()
        self._update_setup_status()
        self._update_run_enabled()

    def clear(self) -> None:
        """Restore the no-surface CFD state without touching external files."""

        self._surface = None
        self._mesh = None
        self.job_edit.clear()
        self.set_result_available(False)
        self.set_setup(CfdSetup())

    def update_length_unit(self, surface: SurfaceModel) -> None:
        """Refresh physical scales while preserving mesh and CFD configuration."""

        if self._surface is None or self._surface.poly_data is not surface.poly_data:
            self.set_surface(surface)
            return
        self._surface = surface
        self.set_result_available(False)
        self._update_estimated_metrics()
        self._update_setup_status()
        self._update_run_enabled()

    def set_setup(self, setup: CfdSetup) -> None:
        """Restore project-owned CFD settings without emitting an edit."""

        self._updating_setup = True
        try:
            self._setup = (
                setup.for_boundary_ids(self._surface.boundaries)
                if self._surface is not None
                else setup
            )
            self.density_spin.setValue(self._setup.density)
            self.viscosity_spin.setValue(self._setup.dynamic_viscosity)
            self.time_step_spin.setValue(self._setup.time_step)
            self.end_time_spin.setValue(self._setup.end_time)
            backend = self._setup.solver_backend
            if backend == "resolve":
                backend = "resolve-cuda"
            backend_index = self.backend_combo.findData(backend)
            self.backend_combo.setCurrentIndex(max(0, backend_index))
            self.process_count_spin.setValue(
                self._setup.mpi_processes if backend == "petsc" else 1
            )
            self.petsc_options_editor.set_options(self._setup.petsc_options)
            self.resolve_options_editor.set_options(self._setup.resolve_options)
            self._rebuild_boundary_table()
            if self._surface is not None:
                self._setup = self.setup
        finally:
            self._updating_setup = False
        self._update_estimated_metrics()
        self._update_setup_status()
        self._update_run_enabled()

    def _rebuild_boundary_table(self) -> None:
        self._condition_widgets = {}
        if self._surface is None:
            self.boundary_table.setRowCount(0)
            return
        conditions = self._setup.conditions_by_id()
        with QSignalBlocker(self.boundary_table):
            self.boundary_table.setRowCount(len(self._surface.boundaries))
            for row, (boundary_id, boundary) in enumerate(
                sorted(self._surface.boundaries.items())
            ):
                tag_item = QTableWidgetItem(boundary.name)
                tag_item.setData(Qt.ItemDataRole.UserRole, boundary_id)
                tag_item.setToolTip(
                    f"Internal boundary ID {boundary_id}: {boundary.name}"
                )
                self.boundary_table.setItem(row, 0, tag_item)

                condition = conditions.get(
                    boundary_id,
                    CfdBoundaryCondition(boundary_id),
                )
                kind_combo = QComboBox()
                kind_combo.addItem("Unassigned", "unassigned")
                kind_combo.addItem("Velocity", "velocity_inlet")
                kind_combo.addItem("Pressure", "pressure")
                kind_combo.setCurrentIndex(
                    max(0, kind_combo.findData(condition.kind.value))
                )

                value_spin = CompactDoubleSpinBox()
                value_spin.setDecimals(8)
                value_spin.setRange(-1.0e12, 1.0e12)
                value_spin.setValue(condition.value)

                profile_combo = QComboBox()
                profile_combo.addItem("Poiseuille", "poisson")
                profile_combo.addItem("Uniform", "uniform")
                profile_combo.setCurrentIndex(
                    max(0, profile_combo.findData(condition.profile))
                )

                self.boundary_table.setCellWidget(row, 1, kind_combo)
                self.boundary_table.setCellWidget(row, 2, value_spin)
                self.boundary_table.setCellWidget(row, 3, profile_combo)
                self._condition_widgets[boundary_id] = (
                    kind_combo,
                    value_spin,
                    profile_combo,
                )
                kind_combo.currentIndexChanged.connect(
                    lambda _index, current_id=boundary_id: self._condition_changed(
                        current_id
                    )
                )
                value_spin.valueChanged.connect(self._emit_setup)
                profile_combo.currentIndexChanged.connect(self._emit_setup)
                self._update_condition_controls(boundary_id)

    def _condition_from_widgets(self, boundary_id: int) -> CfdBoundaryCondition:
        kind_combo, value_spin, profile_combo = self._condition_widgets[boundary_id]
        return CfdBoundaryCondition(
            boundary_id=boundary_id,
            kind=str(kind_combo.currentData()),
            value=value_spin.value(),
            profile=str(profile_combo.currentData()),
        )

    def _condition_changed(self, boundary_id: int) -> None:
        self._update_condition_controls(boundary_id)
        self._emit_setup()

    def _update_condition_controls(self, boundary_id: int) -> None:
        kind_combo, value_spin, profile_combo = self._condition_widgets[boundary_id]
        kind = CfdBoundaryConditionKind(str(kind_combo.currentData()))
        value_spin.setEnabled(
            not self._busy
            and kind
            in (
                CfdBoundaryConditionKind.VELOCITY_INLET,
                CfdBoundaryConditionKind.PRESSURE,
            )
        )
        profile_combo.setEnabled(
            not self._busy and kind is CfdBoundaryConditionKind.VELOCITY_INLET
        )
        if kind is CfdBoundaryConditionKind.VELOCITY_INLET:
            value_spin.setSuffix(" m/s")
        elif kind is CfdBoundaryConditionKind.PRESSURE:
            value_spin.setSuffix(" Pa")
        else:
            value_spin.setSuffix("")

    def _emit_setup(self, *_args: object) -> None:
        if self._updating_setup:
            return
        self._setup = self.setup
        self._update_estimated_metrics()
        self._update_setup_status()
        self._update_run_enabled()
        self.setup_changed.emit(self._setup)

    def _emit_boundary_selection(self) -> None:
        selected_rows = self.boundary_table.selectionModel().selectedRows()
        if not selected_rows:
            self.boundary_selected.emit(None)
            return
        item = self.boundary_table.item(selected_rows[0].row(), 0)
        self.boundary_selected.emit(
            item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        )

    def _update_setup_status(self) -> None:
        if self._surface is None:
            self.boundary_value.setText("No boundary tags loaded")
        else:
            conditions = self._setup.conditions_by_id()
            assigned = sum(
                condition.kind is not CfdBoundaryConditionKind.UNASSIGNED
                for condition in conditions.values()
            )
            total = len(self._surface.boundaries)
            self.boundary_value.setText(
                f"{total} boundary tag(s) · {assigned} assigned · "
                f"{total - assigned} unassigned"
            )
        self._update_run_checklist()
        if self._busy:
            return
        blocker = self._run_blocker()
        if blocker is None:
            if self._runtime_available:
                self.status_value.setText("Ready to create and run a CFD case")
            else:
                self.status_value.setText(
                    "Case is ready; configure a CFD runtime to run it"
                )
        else:
            self.status_value.setText(blocker)

    def _boundary_assignment_error(self) -> str | None:
        """Report whether every boundary has a selected condition."""

        if self._surface is None:
            return "Load a surface or Gmsh volume mesh"
        expected = set(self._surface.boundaries)
        conditions = self._setup.conditions_by_id()
        if set(conditions) != expected or any(
            condition.kind is CfdBoundaryConditionKind.UNASSIGNED
            for condition in conditions.values()
        ):
            return "Assign a condition to every boundary tag"
        return None

    def _mesh_validation_error(self) -> str | None:
        if self._surface is None:
            return "Load a surface or Gmsh volume mesh"
        if self._mesh is None:
            return "Generate or import a current volume mesh"
        current_names = {
            boundary.name for boundary in self._surface.boundaries.values()
        }
        if set(self._mesh.boundary_physical_tags) != current_names:
            return "Boundary tags changed; update the volume mesh"
        return None

    def _time_validation_error(self) -> str | None:
        ratio = self._setup.end_time / self._setup.time_step
        if not math.isclose(
            ratio,
            round(ratio),
            rel_tol=0.0,
            abs_tol=1.0e-10,
        ):
            return "End time must be a multiple of the time step"
        return None

    def _set_readiness(
        self, key: str, ready: bool, detail: str = "", tooltip: str | None = None
    ) -> None:
        label = self.readiness_labels[key]
        title = self._readiness_titles[key]
        suffix = f" — {detail}" if detail else ""
        label.setText(f"{'✓' if ready else '○'} {title}{suffix}")
        label.setToolTip(detail if tooltip is None else tooltip)
        label.setProperty("readiness", "ready" if ready else "pending")
        style = label.style()
        style.unpolish(label)
        style.polish(label)

    def _update_run_checklist(self) -> None:
        mesh_error = self._mesh_validation_error()
        self._set_readiness(
            "mesh",
            mesh_error is None,
            self._mesh.output_path.name
            if mesh_error is None and self._mesh
            else (
                "Not generated"
                if self._surface is not None and self._mesh is None
                else ("Out of date" if self._mesh is not None else "Required")
            ),
            mesh_error,
        )
        time_error = self._time_validation_error()
        self._set_readiness(
            "setup",
            time_error is None,
            "" if time_error is None else "Check time controls",
            time_error,
        )
        boundary_error = self._boundary_assignment_error()
        self._set_readiness(
            "boundaries",
            boundary_error is None,
            "Complete" if boundary_error is None else "Incomplete",
            boundary_error,
        )
        if self.backend_combo.currentData() == "petsc":
            process_count = self.process_count_spin.value()
            process_label = "process" if process_count == 1 else "processes"
            solver_detail = f"PETSc · {process_count} MPI {process_label}"
        else:
            solver_detail = "ReSolve · GPU"
        self._set_readiness("solver", True, solver_detail)
        self._set_readiness(
            "runtime",
            self._runtime_available,
            self._runtime_detail if self._runtime_available else "Not detected",
            self._runtime_detail,
        )

    def set_runtime_status(self, available: bool, detail: str) -> None:
        self._runtime_available = bool(available)
        self._runtime_detail = detail
        self._update_setup_status()

    def _format_metric_length(self, value_meters: float) -> str:
        if self._surface is None:
            return "—"
        scales = {"mm": 1.0e-3, "cm": 1.0e-2, "m": 1.0}
        unit = self._surface.length_unit
        return f"{value_meters / scales[unit]:.4g} {unit}"

    @staticmethod
    def _format_metric_time(value_seconds: float) -> str:
        if value_seconds < 0.1:
            return f"{value_seconds * 1000.0:.4g} ms"
        return f"{value_seconds:.4g} s"

    def _set_metric_state(self, state: str) -> None:
        self.estimated_cfl_value.setProperty("metricState", state)
        self.flow_metrics_note.setProperty("metricState", state)
        for label in (self.estimated_cfl_value, self.flow_metrics_note):
            style = label.style()
            style.unpolish(label)
            style.polish(label)

    def _clear_estimated_metrics(self, reason: str) -> None:
        for label in (
            self.reynolds_number_value,
            self.estimated_cfl_value,
            self.hydraulic_diameter_value,
            self.minimum_edge_value,
            self.estimated_mean_velocity_value,
            self.recommended_time_step_value,
        ):
            label.setText("—")
        self.flow_metrics_note.setText(f"Unavailable: {reason}.")
        self._set_metric_state("pending")

    def _update_estimated_metrics(self) -> None:
        if self._surface is None:
            self._clear_estimated_metrics("load a surface or Gmsh volume mesh")
            return
        if self._mesh is None:
            self._clear_estimated_metrics("generate or import the current volume mesh")
            return
        try:
            metrics = estimate_cfd_flow_metrics(
                self._surface,
                self._setup,
                self._mesh.minimum_edge_length,
            )
        except CfdMetricsError as error:
            self._clear_estimated_metrics(str(error))
            return

        self.reynolds_number_value.setText(f"{metrics.reynolds_number:.4g}")
        self.estimated_cfl_value.setText(f"{metrics.estimated_max_cfl:.4g}")
        self.hydraulic_diameter_value.setText(
            self._format_metric_length(metrics.hydraulic_diameter)
        )
        self.minimum_edge_value.setText(
            self._format_metric_length(metrics.minimum_edge_length)
        )
        self.estimated_mean_velocity_value.setText(
            f"{metrics.estimated_mean_velocity:.4g} m/s"
        )
        self.recommended_time_step_value.setText(
            self._format_metric_time(metrics.recommended_time_step)
        )

        if metrics.inlet_profile == "poisson":
            basis = (
                "Re uses an estimated mean velocity equal to half the configured "
                "Poiseuille peak; CFL uses the peak velocity."
            )
        else:
            basis = "Re and CFL use the configured uniform velocity boundary."
        if metrics.estimated_max_cfl <= 1.0:
            state = "good"
            guidance = "Estimated CFL is within the usual pre-run target (≤ 1)."
        elif metrics.estimated_max_cfl <= 2.0:
            state = "caution"
            guidance = "Estimated CFL exceeds 1; consider a smaller time step."
        else:
            state = "warning"
            guidance = "Estimated CFL is high; reduce the time step before running."
        self.flow_metrics_note.setText(f"{basis} {guidance}")
        self._set_metric_state(state)

    def _run_blocker(self) -> str | None:
        if self._surface is None:
            return "Load a surface or Gmsh volume mesh"
        error = self._setup.validation_error(self._surface.boundaries)
        if error is not None:
            return error
        if self._mesh is None:
            return "Generate or import a current volume mesh for CFD"
        current_names = {
            boundary.name for boundary in self._surface.boundaries.values()
        }
        if set(self._mesh.boundary_physical_tags) != current_names:
            return "Boundary tags changed; regenerate or re-import the volume mesh"
        if not self.job_directory:
            return "Choose a CFD job directory"
        job_path = Path(self.job_directory).expanduser()
        try:
            if job_path.exists() and not job_path.is_dir():
                return "Choose a CFD job directory, not a file"
            if job_path.exists():
                next(job_path.iterdir(), None)
        except OSError:
            return "CFD job directory cannot be inspected"
        return None

    def set_mesh_summary(self, summary: GmshMeshSummary) -> None:
        self._mesh = summary
        self._update_estimated_metrics()
        self._update_setup_status()
        self._update_run_enabled()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if busy:
            self.set_result_available(False)
        for control in (
            self.job_edit,
            self.browse_button,
            self.density_spin,
            self.viscosity_spin,
            self.time_step_spin,
            self.end_time_spin,
            self.process_count_spin,
            self.advanced_button,
            self.backend_combo,
            self.boundary_table,
            self.runtime_settings_button,
        ):
            control.setEnabled(not busy)
        self.petsc_options_editor.set_editable(not busy)
        self.resolve_options_editor.set_editable(not busy)
        for boundary_id in self._condition_widgets:
            self._update_condition_controls(boundary_id)
        self.cancel_button.setEnabled(busy)
        if busy:
            self.status_value.setText("Starting CFD…")
            self.progress_bar.setRange(0, 0)
        self._update_run_enabled()

    def set_progress(self, event: dict[str, object]) -> None:
        if event.get("type") == "stage":
            message = event.get("message")
            if isinstance(message, str):
                self.status_value.setText(message)
            return
        if event.get("type") != "solve":
            return
        step = event.get("step")
        total = event.get("total")
        if isinstance(step, int) and isinstance(total, int) and total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(step)

    def set_completed(self, result_path: Path) -> None:
        self.set_busy(False)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        self.status_value.setText(f"Completed: {result_path}")

    def set_error(self, message: str) -> None:
        self.set_busy(False)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.status_value.setText(message)

    def set_canceled(self) -> None:
        self.set_busy(False)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.status_value.setText("CFD run canceled")

    def set_result_available(self, available: bool) -> None:
        """Enable result-display controls only while flow data is present."""

        self._result_available = bool(available)
        if not self._result_available:
            self.stop_result_playback()
            self._result_times = ()
            with QSignalBlocker(self.result_time_slider):
                self.result_time_slider.setRange(0, 0)
                self.result_time_slider.setValue(0)
            self._update_result_time_label()
        self.result_status_value.setText(
            self._loaded_result_status()
            if self._result_available
            else "Run CFD to load a flow result"
        )
        self._update_result_controls()

    def set_result_times(
        self,
        times: tuple[float, ...],
        current_index: int | None = None,
    ) -> None:
        """Configure navigation for the saved XDMF time levels."""

        normalized = tuple(float(value) for value in times)
        if any(not math.isfinite(value) for value in normalized):
            raise ValueError("CFD result times must be finite")
        self.stop_result_playback()
        self._result_times = normalized
        if not normalized:
            self.set_result_available(False)
            return
        selected = len(normalized) - 1 if current_index is None else current_index
        if not 0 <= selected < len(normalized):
            raise IndexError(f"CFD time-step index is out of range: {selected}")
        with QSignalBlocker(self.result_time_slider):
            self.result_time_slider.setRange(0, len(normalized) - 1)
            self.result_time_slider.setValue(selected)
        self._result_available = True
        self.result_status_value.setText(self._loaded_result_status())
        self._update_result_time_label()
        self._update_result_controls()

    @property
    def result_view_state(self) -> CfdResultViewState:
        """Return the result controls that belong to the saved project."""

        return CfdResultViewState(
            velocity_component=self.velocity_component,
            fixed_color_range=self.fixed_color_range_checkbox.isChecked(),
            color_range_minimum=self.color_range_minimum_spin.value(),
            color_range_maximum=self.color_range_maximum_spin.value(),
            time_step_index=(self.current_time_step if self._result_times else None),
            slice_visible=self.slice_checkbox.isChecked(),
            slice_axis=self.slice_axis,
            slice_position=self.slice_position,
            slice_smoothing=self.slice_smooth_checkbox.isChecked(),
            slice_widget_visible=self.slice_widget_checkbox.isChecked(),
            slice_context_visible=self.slice_context_checkbox.isChecked(),
        )

    def restore_result_view_state(self, state: CfdResultViewState) -> None:
        """Restore controls without emitting user-edit signals."""

        controls = (
            self.velocity_component_combo,
            self.fixed_color_range_checkbox,
            self.color_range_minimum_spin,
            self.color_range_maximum_spin,
            self.slice_checkbox,
            self.slice_axis_combo,
            self.slice_position_slider,
            self.slice_smooth_checkbox,
            self.slice_widget_checkbox,
            self.slice_context_checkbox,
        )
        blockers = [QSignalBlocker(control) for control in controls]
        try:
            self.velocity_component_combo.setCurrentIndex(
                self.velocity_component_combo.findData(state.velocity_component)
            )
            self.fixed_color_range_checkbox.setChecked(state.fixed_color_range)
            self.color_range_minimum_spin.setValue(state.color_range_minimum)
            self.color_range_maximum_spin.setValue(state.color_range_maximum)
            self.slice_checkbox.setChecked(state.slice_visible)
            self.slice_axis_combo.setCurrentText(state.slice_axis.upper())
            position = round(state.slice_position * 100.0)
            self.slice_position_slider.setValue(position)
            self.slice_smooth_checkbox.setChecked(state.slice_smoothing)
            self.slice_widget_checkbox.setChecked(state.slice_widget_visible)
            self.slice_context_checkbox.setChecked(state.slice_context_visible)
        finally:
            del blockers
        self._update_slice_position_label(self.slice_position_slider.value())
        self._update_color_range_controls()
        self._update_slice_controls()

    @property
    def current_time_step(self) -> int:
        return self.result_time_slider.value()

    def stop_result_playback(self) -> None:
        """Stop time-series playback and restore the play-button state."""

        self.result_playback_timer.stop()
        self._set_playback_icon(False)

    def set_automatic_color_range(self, lower: float, upper: float) -> None:
        """Show the active data range without disturbing a fixed range."""

        if (
            self.fixed_color_range_checkbox.isChecked()
            or not math.isfinite(lower)
            or not math.isfinite(upper)
            or lower >= upper
        ):
            return
        with (
            QSignalBlocker(self.color_range_minimum_spin),
            QSignalBlocker(self.color_range_maximum_spin),
        ):
            self.color_range_minimum_spin.setValue(lower)
            self.color_range_maximum_spin.setValue(upper)
            if (
                self.color_range_minimum_spin.value()
                >= self.color_range_maximum_spin.value()
            ):
                center = (lower + upper) * 0.5
                display_step = 10.0 ** -self.color_range_minimum_spin.decimals()
                padding = max(display_step, abs(center) * 1.0e-8)
                self.color_range_minimum_spin.setValue(center - padding)
                self.color_range_maximum_spin.setValue(center + padding)

    def _set_playback_icon(self, paused: bool) -> None:
        standard_icon = (
            QStyle.StandardPixmap.SP_MediaPause
            if paused
            else QStyle.StandardPixmap.SP_MediaPlay
        )
        self.play_time_button.setIcon(self.style().standardIcon(standard_icon))
        self.play_time_button.setToolTip(
            "Pause time-series playback" if paused else "Play the saved time steps"
        )

    def _loaded_result_status(self) -> str:
        if not self._result_times:
            return "Flow result loaded"
        count = len(self._result_times)
        suffix = "step" if count == 1 else "steps"
        return f"Flow result loaded · {count} saved time {suffix}"

    def _update_result_time_label(self) -> None:
        if not self._result_times:
            self.result_time_label.setText("No saved time steps")
            return
        index = self.result_time_slider.value()
        self.result_time_label.setText(
            f"Step {index + 1} / {len(self._result_times)} · "
            f"t = {self._result_times[index]:.6g} s"
        )

    def _select_result_time(self, index: int) -> None:
        self._update_result_time_label()
        self._update_result_controls()
        if self._result_available and self._result_times:
            self.time_step_changed.emit(index)

    def _step_result_time(self, offset: int) -> None:
        self.stop_result_playback()
        target = self.result_time_slider.value() + offset
        self.result_time_slider.setValue(
            max(0, min(target, len(self._result_times) - 1))
        )

    def _toggle_result_playback(self) -> None:
        if self.result_playback_timer.isActive():
            self.stop_result_playback()
            return
        if len(self._result_times) < 2:
            return
        if self.result_time_slider.value() == len(self._result_times) - 1:
            self.result_time_slider.setValue(0)
        self._set_playback_icon(True)
        self.result_playback_timer.start()

    def _advance_result_playback(self) -> None:
        next_index = self.result_time_slider.value() + 1
        if next_index >= len(self._result_times):
            self.stop_result_playback()
            return
        self.result_time_slider.setValue(next_index)

    def _emit_velocity_component(self, *_args: object) -> None:
        self.velocity_component_changed.emit(self.velocity_component)

    def _emit_color_range(self, *_args: object) -> None:
        lower = self.color_range_minimum_spin.value()
        upper = self.color_range_maximum_spin.value()
        if lower >= upper:
            return
        self.color_range_changed.emit(
            self.fixed_color_range_checkbox.isChecked(),
            lower,
            upper,
        )

    def _emit_slice(self, *_args: object) -> None:
        self.slice_changed.emit(
            self.slice_checkbox.isChecked(),
            self.slice_axis,
            self.slice_position,
        )

    def _emit_slice_position(self, *_args: object) -> None:
        self.slice_position_changed.emit(self.slice_position)

    def set_slice_position(self, position: float) -> None:
        """Synchronize the slider with a manually moved slice plane."""

        value = max(0, min(100, round(float(position) * 100.0)))
        with QSignalBlocker(self.slice_position_slider):
            self.slice_position_slider.setValue(value)
        self._update_slice_position_label(value)

    def _update_slice_position_label(self, value: int) -> None:
        self.slice_position_label.setText(f"{value}%")

    def _update_slice_controls(self, *_args: object) -> None:
        enabled = self._result_available and self.slice_checkbox.isChecked()
        self.slice_axis_combo.setEnabled(enabled)
        self.slice_position_slider.setEnabled(enabled)
        self.slice_position_label.setEnabled(enabled)
        self.slice_smooth_checkbox.setEnabled(enabled)
        self.slice_widget_checkbox.setEnabled(enabled)
        self.slice_context_checkbox.setEnabled(enabled)
        self.slice_help_label.setEnabled(enabled)

    def _update_color_range_controls(self, *_args: object) -> None:
        fixed = self._result_available and self.fixed_color_range_checkbox.isChecked()
        self.color_range_minimum_spin.setEnabled(fixed)
        self.color_range_maximum_spin.setEnabled(fixed)

    def _update_result_controls(self) -> None:
        self.velocity_component_combo.setEnabled(self._result_available)
        self.fixed_color_range_checkbox.setEnabled(self._result_available)
        self.slice_checkbox.setEnabled(self._result_available)
        self.legend_help_label.setEnabled(self._result_available)
        has_timeline = self._result_available and len(self._result_times) > 1
        current_step = self.result_time_slider.value()
        self.result_time_label.setEnabled(self._result_available)
        self.result_time_slider.setEnabled(has_timeline)
        self.previous_time_button.setEnabled(has_timeline and current_step > 0)
        self.play_time_button.setEnabled(has_timeline)
        self.next_time_button.setEnabled(
            has_timeline and current_step < len(self._result_times) - 1
        )
        self._update_color_range_controls()
        self._update_slice_controls()

    def _toggle_advanced_settings(self, expanded: bool) -> None:
        self.advanced_button.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.advanced_widget.setVisible(expanded)

    def _update_backend_controls(self, *_args: object) -> None:
        petsc_selected = self.backend_combo.currentData() == "petsc"
        if not petsc_selected and self.process_count_spin.value() != 1:
            with QSignalBlocker(self.process_count_spin):
                self.process_count_spin.setValue(1)
        self.process_count_spin.setEnabled(not self._busy and petsc_selected)
        self.solver_options_stack.setCurrentIndex(0 if petsc_selected else 1)
        self.petsc_options_editor.set_editable(not self._busy and petsc_selected)
        self.resolve_options_editor.set_editable(not self._busy and not petsc_selected)

    def _update_run_enabled(self) -> None:
        blocker = self._run_blocker()
        self.run_button.setEnabled(not self._busy and blocker is None)
        self.run_button.setToolTip(blocker or "")
        self._update_setup_status()
        self._update_backend_controls()
