"""Create portable femx-cfd forward jobs from Studio meshes."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from studio.meshing import GmshMeshSummary
from studio.model import (
    CfdBoundaryConditionKind,
    CfdSetup,
    SolverOption,
    SurfaceModel,
    petsc_options_arguments,
)


CASE_FORMAT = "femx-cfd-forward"
CASE_VERSION = 1


CfdCaseOptions = CfdSetup


def _resolve_option_value(option: SolverOption) -> object:
    """Give known ReSolve option values their runtime scalar types."""

    if option.name in {"max_its", "restart"}:
        return int(option.value)
    if option.name == "rtol":
        return float(option.value)
    if option.name == "flexible":
        normalized = option.value.casefold()
        if normalized not in {"true", "false"}:
            raise ValueError("ReSolve option 'flexible' must be true or false")
        return normalized == "true"
    if not option.value:
        raise ValueError(f"ReSolve option '{option.name}' needs a value")
    return option.value


@dataclass(frozen=True, slots=True)
class CfdJobFiles:
    """Paths created for one portable Studio CFD job."""

    directory: Path
    case_path: Path
    mesh_path: Path
    result_path: Path


def build_forward_case(
    surface: SurfaceModel,
    mesh: GmshMeshSummary,
    options: CfdSetup,
    mesh_filename: str = "mesh.msh",
) -> dict[str, object]:
    """Build a femx-forward case from geometric tags and CFD assignments."""

    surface.validate()
    if not mesh.output_path.is_file():
        raise FileNotFoundError(f"generated mesh does not exist: {mesh.output_path}")
    current_names = {boundary.name for boundary in surface.boundaries.values()}
    if set(mesh.boundary_physical_tags) != current_names:
        raise ValueError("generated mesh is stale; regenerate it after boundary edits")
    setup_error = options.validation_error(surface.boundaries)
    if setup_error is not None:
        raise ValueError(setup_error)
    conditions = options.conditions_by_id()
    inlet_condition = next(
        condition
        for condition in conditions.values()
        if (
            condition.kind is CfdBoundaryConditionKind.VELOCITY_INLET
            and condition.value > 0.0
        )
    )
    inlet = surface.boundaries[inlet_condition.boundary_id]

    profile_value = (
        {"kind": "poisson", "peak": inlet_condition.value}
        if inlet_condition.profile == "poisson"
        else {"kind": "uniform", "value": inlet_condition.value}
    )
    boundary_conditions: list[dict[str, object]] = []
    for boundary_id in sorted(surface.boundaries):
        condition = conditions[boundary_id]
        boundary = surface.boundaries[boundary_id]
        if (
            condition.kind is CfdBoundaryConditionKind.NO_SLIP
            or (
                condition.kind is CfdBoundaryConditionKind.VELOCITY_INLET
                and condition.value == 0.0
            )
        ):
            boundary_conditions.append({"boundary": boundary.name, "kind": "no_slip"})
        elif condition.kind is CfdBoundaryConditionKind.PRESSURE:
            boundary_conditions.append(
                {
                    "boundary": boundary.name,
                    "kind": "pressure",
                    "value": condition.value,
                }
            )
    solver = {"backend": options.solver_backend}
    if options.solver_backend == "petsc":
        arguments = petsc_options_arguments(options.petsc_options)
        if arguments:
            solver["petsc_options"] = arguments
    elif options.solver_backend == "resolve-cuda" and options.resolve_options:
        solver["options"] = {
            option.name: _resolve_option_value(option)
            for option in options.resolve_options
        }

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


def _atomic_copy(source: Path, destination: Path) -> None:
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


def _atomic_json(path: Path, value: object) -> None:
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


def write_cfd_job(
    directory: str | Path,
    surface: SurfaceModel,
    mesh: GmshMeshSummary,
    options: CfdCaseOptions,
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
