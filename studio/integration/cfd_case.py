"""Create portable femx-cfd forward jobs from Studio meshes."""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from studio.meshing import GmshMeshSummary
from studio.model import BoundaryType, SurfaceModel


CASE_FORMAT = "femx-cfd-forward"
CASE_VERSION = 1


@dataclass(frozen=True, slots=True)
class CfdCaseOptions:
    """User-editable physical and numerical options for a forward run."""

    density: float = 1050.0
    dynamic_viscosity: float = 0.0035
    time_step: float = 0.001
    end_time: float = 0.1
    inlet_velocity: float = 0.2
    inlet_profile: str = "poisson"
    solver_backend: str = "petsc"
    petsc_options: str = (
        "-ksp_type fgmres -pc_type bjacobi -sub_pc_type ilu -ksp_rtol 1e-8"
    )

    def __post_init__(self) -> None:
        positive = {
            "density": self.density,
            "dynamic_viscosity": self.dynamic_viscosity,
            "time_step": self.time_step,
            "end_time": self.end_time,
            "inlet_velocity": self.inlet_velocity,
        }
        for name, value in positive.items():
            if not math.isfinite(value) or value <= 0.0:
                raise ValueError(f"{name} must be positive and finite")
        ratio = self.end_time / self.time_step
        steps = int(round(ratio))
        if not math.isclose(ratio, steps, rel_tol=0.0, abs_tol=1.0e-10):
            raise ValueError("end_time must be an integer multiple of time_step")
        if self.inlet_profile not in ("poisson", "uniform"):
            raise ValueError("inlet_profile must be 'poisson' or 'uniform'")
        if not self.solver_backend:
            raise ValueError("solver_backend must not be empty")


@dataclass(frozen=True, slots=True)
class CfdJobFiles:
    """Paths created for one portable Studio CFD job."""

    directory: Path
    case_path: Path
    mesh_path: Path
    result_path: Path


def _classified_boundaries(surface: SurfaceModel):
    classified = {
        kind: [
            boundary
            for boundary in surface.boundaries.values()
            if boundary.kind is kind
        ]
        for kind in BoundaryType
    }
    if classified[BoundaryType.OTHER]:
        names = ", ".join(
            boundary.name for boundary in classified[BoundaryType.OTHER]
        )
        raise ValueError(
            f"classify every boundary before CFD; still marked other: {names}"
        )
    if len(classified[BoundaryType.INLET]) != 1:
        raise ValueError("CFD requires exactly one boundary classified as inlet")
    if not classified[BoundaryType.OUTLET]:
        raise ValueError("CFD requires at least one boundary classified as outlet")
    if not classified[BoundaryType.WALL]:
        raise ValueError("CFD requires at least one boundary classified as wall")
    return classified


def build_forward_case(surface: SurfaceModel,
                       mesh: GmshMeshSummary,
                       options: CfdCaseOptions,
                       mesh_filename: str = "mesh.msh"
    ) -> dict[str, object]:
    """Build a femx-forward case from current boundary semantics."""

    surface.validate()
    if not mesh.output_path.is_file():
        raise FileNotFoundError(f"generated mesh does not exist: {mesh.output_path}")
    current_names = {boundary.name for boundary in surface.boundaries.values()}
    if set(mesh.boundary_physical_tags) != current_names:
        raise ValueError("generated mesh is stale; regenerate it after boundary edits")
    classified = _classified_boundaries(surface)
    inlet = classified[BoundaryType.INLET][0]

    profile_value = (
        {"kind": "poisson", "peak": options.inlet_velocity}
        if options.inlet_profile == "poisson"
        else {"kind": "uniform", "value": options.inlet_velocity}
    )
    boundary_conditions = [
        {"boundary": boundary.name, "kind": "no_slip"}
        for boundary in classified[BoundaryType.WALL]
    ]
    boundary_conditions.extend(
        {
            "boundary": boundary.name,
            "kind": "pressure",
            "value": 0.0,
        }
        for boundary in classified[BoundaryType.OUTLET]
    )
    solver = {"backend": options.solver_backend}
    if options.solver_backend == "petsc" and options.petsc_options.strip():
        solver["petsc_options"] = options.petsc_options.strip()

    return {
        "format": CASE_FORMAT,
        "version": CASE_VERSION,
        "mesh": {
            "path": mesh_filename,
            "length_unit": surface.length_unit,
        },
        "fluid": {
            "rho": options.density,
            "mu": options.dynamic_viscosity,
        },
        "time": {
            "dt": options.time_step,
            "end_time": options.end_time,
        },
        "inlet": {
            "boundary": inlet.name,
            "normal": "auto",
            "profile": profile_value,
            "waveform": {"kind": "uniform", "value": 1.0},
        },
        "boundary_conditions": boundary_conditions,
        "solver": solver,
    }


def _atomic_copy(source: Path,
                 destination: Path
    ) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=destination.parent,
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _atomic_json(path: Path,
                 value: object
    ) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        temporary.write_text(
            json.dumps(value, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_cfd_job(directory: str | Path,
                  surface: SurfaceModel,
                  mesh: GmshMeshSummary,
                  options: CfdCaseOptions
    ) -> CfdJobFiles:
    """Create a self-contained case and mesh without overwriting prior runs."""

    job_directory = Path(directory).expanduser().resolve()
    if job_directory.exists() and any(job_directory.iterdir()):
        raise FileExistsError(f"CFD job directory is not empty: {job_directory}")
    job_directory.mkdir(parents=True, exist_ok=True)

    mesh_path = job_directory / "mesh.msh"
    case_path = job_directory / "case.yaml"
    case = build_forward_case(surface, mesh, options, mesh_path.name)
    _atomic_copy(mesh.output_path, mesh_path)
    _atomic_json(case_path, case)
    return CfdJobFiles(
        directory=job_directory,
        case_path=case_path,
        mesh_path=mesh_path,
        result_path=job_directory / "result",
    )
