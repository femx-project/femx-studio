"""Forward-CFD setup and execution controls."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from studio.integration import CfdCaseOptions
from studio.meshing import GmshMeshSummary
from studio.model import BoundaryType, SurfaceModel


def _positive_spin(object_name: str,
                   value: float,
                   decimals: int = 8
    ) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setObjectName(object_name)
    spin.setDecimals(decimals)
    spin.setRange(1.0e-12, 1.0e12)
    spin.setValue(value)
    return spin


class CfdPanel(QWidget):
    """Collect one forward case and expose run/cancel requests."""

    browse_requested = Signal()
    run_requested = Signal()
    cancel_requested = Signal()

    def __init__(self,
                 parent: QWidget | None = None
        ) -> None:
        super().__init__(parent)
        self.setObjectName("cfdPanel")
        self._surface: SurfaceModel | None = None
        self._mesh: GmshMeshSummary | None = None
        self._boundaries_ready = False
        self._busy = False

        self.status_value = QLabel(
            "Generate a volume mesh before configuring CFD"
        )
        self.status_value.setObjectName("cfdStatus")
        self.status_value.setWordWrap(True)

        self.boundary_value = QLabel("Inlet — · Outlet — · Wall —")
        self.boundary_value.setObjectName("cfdBoundarySummary")
        self.boundary_value.setWordWrap(True)

        self.job_edit = QLineEdit()
        self.job_edit.setObjectName("cfdJobPathEdit")
        self.job_edit.setPlaceholderText("Choose a new CFD job directory")
        self.job_edit.textChanged.connect(self._update_run_enabled)
        self.browse_button = QPushButton("Browse…")
        self.browse_button.setObjectName("browseCfdJobButton")
        self.browse_button.clicked.connect(self.browse_requested)
        job_layout = QHBoxLayout()
        job_layout.addWidget(self.job_edit, 1)
        job_layout.addWidget(self.browse_button)

        self.environment_edit = QLineEdit("femx-cfd")
        self.environment_edit.setObjectName("cfdEnvironmentEdit")
        self.environment_edit.setToolTip(
            "Conda environment containing the femx-forward command"
        )
        self.environment_edit.textChanged.connect(self._update_run_enabled)

        self.density_spin = _positive_spin("cfdDensitySpin", 1050.0, 4)
        self.density_spin.setSuffix(" kg/m³")
        self.viscosity_spin = _positive_spin("cfdViscositySpin", 0.0035, 8)
        self.viscosity_spin.setSuffix(" Pa·s")
        self.time_step_spin = _positive_spin("cfdTimeStepSpin", 0.001, 8)
        self.time_step_spin.setSuffix(" s")
        self.end_time_spin = _positive_spin("cfdEndTimeSpin", 0.1, 6)
        self.end_time_spin.setSuffix(" s")
        self.inlet_velocity_spin = _positive_spin(
            "cfdInletVelocitySpin",
            0.2,
            6,
        )
        self.inlet_velocity_spin.setSuffix(" m/s")

        self.profile_combo = QComboBox()
        self.profile_combo.setObjectName("cfdInletProfileCombo")
        self.profile_combo.addItem("Poiseuille (peak velocity)", "poisson")
        self.profile_combo.addItem("Uniform", "uniform")

        self.backend_combo = QComboBox()
        self.backend_combo.setObjectName("cfdSolverBackendCombo")
        self.backend_combo.addItems(("petsc", "dense"))
        self.backend_combo.currentTextChanged.connect(self._update_backend_controls)

        self.petsc_options_edit = QLineEdit(
            "-ksp_type fgmres -pc_type bjacobi -sub_pc_type ilu -ksp_rtol 1e-8"
        )
        self.petsc_options_edit.setObjectName("cfdPetscOptionsEdit")

        form = QFormLayout()
        form.addRow("Job directory", job_layout)
        form.addRow("Conda environment", self.environment_edit)
        form.addRow("Density", self.density_spin)
        form.addRow("Dynamic viscosity", self.viscosity_spin)
        form.addRow("Time step", self.time_step_spin)
        form.addRow("End time", self.end_time_spin)
        form.addRow("Inlet profile", self.profile_combo)
        form.addRow("Inlet velocity", self.inlet_velocity_spin)
        form.addRow("Solver backend", self.backend_combo)
        form.addRow("PETSc options", self.petsc_options_edit)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("cfdProgressBar")
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)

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

        layout = QVBoxLayout(self)
        layout.addWidget(self.status_value)
        layout.addWidget(self.boundary_value)
        layout.addLayout(form)
        layout.addWidget(self.progress_bar)
        layout.addLayout(button_layout)

    @property
    def job_directory(self) -> str:
        return self.job_edit.text().strip()

    @property
    def conda_environment(self) -> str:
        return self.environment_edit.text().strip()

    @property
    def mesh_summary(self) -> GmshMeshSummary | None:
        return self._mesh

    @property
    def options(self) -> CfdCaseOptions:
        return CfdCaseOptions(
            density=self.density_spin.value(),
            dynamic_viscosity=self.viscosity_spin.value(),
            time_step=self.time_step_spin.value(),
            end_time=self.end_time_spin.value(),
            inlet_velocity=self.inlet_velocity_spin.value(),
            inlet_profile=str(self.profile_combo.currentData()),
            solver_backend=self.backend_combo.currentText(),
            petsc_options=self.petsc_options_edit.text(),
        )

    def set_source_path(self,
                        source_path: str
        ) -> None:
        source = Path(source_path)
        self.job_edit.setText(
            str(source.with_name(f"{source.stem}-cfd"))
        )

    def set_surface(self,
                    surface: SurfaceModel
        ) -> None:
        self._surface = surface
        self._mesh = None
        counts = {
            kind: sum(
                boundary.kind is kind for boundary in surface.boundaries.values()
            )
            for kind in BoundaryType
        }
        self.boundary_value.setText(
            f"Inlet {counts[BoundaryType.INLET]} · "
            f"Outlet {counts[BoundaryType.OUTLET]} · "
            f"Wall {counts[BoundaryType.WALL]}"
        )
        self._boundaries_ready = (
            counts[BoundaryType.INLET] == 1
            and counts[BoundaryType.OUTLET] >= 1
            and counts[BoundaryType.WALL] >= 1
            and counts[BoundaryType.OTHER] == 0
        )
        if self._boundaries_ready:
            self.status_value.setText("Regenerate the volume mesh for CFD")
        else:
            self.status_value.setText(
                "Classify exactly one inlet and at least one outlet and wall"
            )
        self._update_run_enabled()

    def set_mesh_summary(self,
                         summary: GmshMeshSummary
        ) -> None:
        self._mesh = summary
        if self._boundaries_ready:
            self.status_value.setText("Ready to create and run a CFD case")
        self._update_run_enabled()

    def set_busy(self,
                 busy: bool
        ) -> None:
        self._busy = busy
        for control in (
            self.job_edit,
            self.browse_button,
            self.environment_edit,
            self.density_spin,
            self.viscosity_spin,
            self.time_step_spin,
            self.end_time_spin,
            self.inlet_velocity_spin,
            self.profile_combo,
            self.backend_combo,
            self.petsc_options_edit,
        ):
            control.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)
        if busy:
            self.status_value.setText("Starting CFD…")
            self.progress_bar.setRange(0, 0)
        self._update_run_enabled()

    def set_progress(self,
                     event: dict[str, object]
        ) -> None:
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

    def set_completed(self,
                      result_path: Path
        ) -> None:
        self.set_busy(False)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        self.status_value.setText(f"Completed: {result_path}")

    def set_error(self,
                  message: str
        ) -> None:
        self.set_busy(False)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.status_value.setText(message)

    def set_canceled(self) -> None:
        self.set_busy(False)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.status_value.setText("CFD run canceled")

    def _update_backend_controls(self) -> None:
        self.petsc_options_edit.setEnabled(
            not self._busy and self.backend_combo.currentText() == "petsc"
        )

    def _update_run_enabled(self) -> None:
        self.run_button.setEnabled(
            not self._busy
            and self._boundaries_ready
            and self._mesh is not None
            and bool(self.job_directory)
            and bool(self.conda_environment)
        )
        self._update_backend_controls()
