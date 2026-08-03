"""Editable CFD setup kept independently from geometric boundary tags."""

from __future__ import annotations

import math
import shlex
from dataclasses import dataclass
from enum import StrEnum
from typing import Iterable, Mapping

import numpy as np

from .surface import SurfaceModel


_LENGTH_SCALES = {
    "mm": 1.0e-3,
    "cm": 1.0e-2,
    "m": 1.0,
}


class CfdBoundaryConditionKind(StrEnum):
    """Boundary conditions currently supported by femx-cfd forward cases."""

    UNASSIGNED = "unassigned"
    VELOCITY_INLET = "velocity_inlet"
    PRESSURE = "pressure"
    NO_SLIP = "no_slip"


class CfdMetricsError(ValueError):
    """Raised when pre-run flow metrics cannot yet be estimated."""


@dataclass(frozen=True, slots=True)
class SolverOption:
    """One editable solver option name and value."""

    name: str
    value: str = ""

    def __post_init__(self) -> None:
        name = str(self.name).strip().lstrip("-")
        if not name or any(character.isspace() for character in name):
            raise ValueError("solver option names must be nonempty single words")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "value", str(self.value).strip())


def _options_from_arguments(arguments: str) -> tuple[SolverOption, ...]:
    """Convert the legacy PETSc argument line into editable option rows."""

    tokens = shlex.split(arguments)
    options: list[SolverOption] = []
    index = 0
    while index < len(tokens):
        name = tokens[index]
        if not name.startswith("-"):
            raise ValueError("PETSc options must start with an option name")
        value = ""
        if index + 1 < len(tokens) and not tokens[index + 1].startswith("-"):
            index += 1
            value = tokens[index]
        options.append(SolverOption(name, value))
        index += 1
    return tuple(options)


def coerce_solver_options(
    values: str
    | Mapping[str, object]
    | Iterable[SolverOption | tuple[str, object]],
) -> tuple[SolverOption, ...]:
    """Normalize persisted, legacy, and GUI-owned solver options."""

    if isinstance(values, str):
        return _options_from_arguments(values)
    records = values.items() if isinstance(values, Mapping) else values
    options = tuple(
        record
        if isinstance(record, SolverOption)
        else SolverOption(record[0], str(record[1]))
        for record in records
    )
    return options


def petsc_options_arguments(options: Iterable[SolverOption]) -> str:
    """Create the PETSc command-style option string used by femx-cfd."""

    tokens: list[str] = []
    for option in options:
        tokens.append(f"-{option.name}")
        if option.value:
            tokens.append(option.value)
    return shlex.join(tokens)


DEFAULT_PETSC_OPTIONS = (
    SolverOption("ksp_type", "fgmres"),
    SolverOption("pc_type", "bjacobi"),
    SolverOption("sub_pc_type", "ilu"),
    SolverOption("ksp_rtol", "1e-8"),
)
DEFAULT_RESOLVE_OPTIONS = (
    SolverOption("solve", "fgmres"),
    SolverOption("precond", "ilu0"),
    SolverOption("rtol", "1e-8"),
)


@dataclass(frozen=True, slots=True)
class CfdBoundaryCondition:
    """One CFD condition associated with a stable geometric boundary ID."""

    boundary_id: int
    kind: CfdBoundaryConditionKind = CfdBoundaryConditionKind.UNASSIGNED
    value: float = 0.0
    profile: str = "poisson"

    def __post_init__(self) -> None:
        if isinstance(self.boundary_id, bool) or self.boundary_id < 0:
            raise ValueError("boundary_id must be a nonnegative integer")
        object.__setattr__(self, "kind", CfdBoundaryConditionKind(self.kind))
        value = float(self.value)
        if not math.isfinite(value):
            raise ValueError("boundary condition value must be finite")
        if self.profile not in ("poisson", "uniform"):
            raise ValueError("velocity profile must be 'poisson' or 'uniform'")
        object.__setattr__(self, "value", value)


@dataclass(frozen=True, slots=True)
class CfdSetup:
    """Project-owned physical, numerical, and boundary-condition settings."""

    density: float = 1050.0
    dynamic_viscosity: float = 0.0035
    time_step: float = 0.001
    end_time: float = 0.1
    solver_backend: str = "petsc"
    mpi_processes: int = 1
    petsc_options: tuple[SolverOption, ...] = DEFAULT_PETSC_OPTIONS
    resolve_options: tuple[SolverOption, ...] = DEFAULT_RESOLVE_OPTIONS
    boundary_conditions: tuple[CfdBoundaryCondition, ...] = ()

    def __post_init__(self) -> None:
        positive = {
            "density": self.density,
            "dynamic_viscosity": self.dynamic_viscosity,
            "time_step": self.time_step,
            "end_time": self.end_time,
        }
        for name, value in positive.items():
            if not math.isfinite(value) or value <= 0.0:
                raise ValueError(f"{name} must be positive and finite")
        if self.solver_backend not in ("petsc", "resolve-cuda"):
            raise ValueError("solver_backend must be 'petsc' or 'resolve-cuda'")
        if (
            isinstance(self.mpi_processes, bool)
            or not isinstance(self.mpi_processes, int)
            or self.mpi_processes < 1
        ):
            raise ValueError("mpi_processes must be a positive integer")
        if self.solver_backend != "petsc" and self.mpi_processes != 1:
            raise ValueError("parallel processes require PETSc")
        object.__setattr__(
            self,
            "petsc_options",
            coerce_solver_options(self.petsc_options),
        )
        object.__setattr__(
            self,
            "resolve_options",
            coerce_solver_options(self.resolve_options),
        )
        conditions = tuple(self.boundary_conditions)
        ids = [condition.boundary_id for condition in conditions]
        if len(ids) != len(set(ids)):
            raise ValueError("CFD boundary IDs must be unique")
        object.__setattr__(self, "boundary_conditions", conditions)

    def conditions_by_id(self) -> dict[int, CfdBoundaryCondition]:
        return {
            condition.boundary_id: condition for condition in self.boundary_conditions
        }

    def for_boundary_ids(self, boundary_ids: Iterable[int]) -> CfdSetup:
        """Preserve matching conditions and add unassigned new boundaries."""

        existing = self.conditions_by_id()
        conditions = tuple(
            existing.get(boundary_id, CfdBoundaryCondition(boundary_id))
            for boundary_id in sorted(set(boundary_ids))
        )
        return CfdSetup(
            density=self.density,
            dynamic_viscosity=self.dynamic_viscosity,
            time_step=self.time_step,
            end_time=self.end_time,
            solver_backend=self.solver_backend,
            mpi_processes=self.mpi_processes,
            petsc_options=self.petsc_options,
            resolve_options=self.resolve_options,
            boundary_conditions=conditions,
        )

    def validation_error(self, boundary_ids: Iterable[int]) -> str | None:
        ratio = self.end_time / self.time_step
        steps = int(round(ratio))
        if not math.isclose(ratio, steps, rel_tol=0.0, abs_tol=1.0e-10):
            return "End time must be an integer multiple of the time step"
        expected = set(boundary_ids)
        conditions = self.conditions_by_id()
        if set(conditions) != expected:
            return "Assign a CFD condition to every boundary tag"
        if any(
            condition.kind is CfdBoundaryConditionKind.UNASSIGNED
            for condition in conditions.values()
        ):
            return "Assign a CFD condition to every boundary tag"
        velocities = tuple(
            condition
            for condition in conditions.values()
            if condition.kind is CfdBoundaryConditionKind.VELOCITY_INLET
        )
        if not velocities:
            return "Assign at least one velocity boundary"
        if any(condition.value < 0.0 for condition in velocities):
            return "Velocity values must be zero or positive"
        positive_velocities = tuple(
            condition
            for condition in velocities
            if condition.value > 0.0
        )
        if not positive_velocities:
            return "Set one positive velocity boundary"
        if len(positive_velocities) > 1:
            return "Only one positive velocity boundary is currently supported"
        if not any(
            condition.kind is CfdBoundaryConditionKind.PRESSURE
            for condition in conditions.values()
        ):
            return "Assign at least one pressure boundary"
        return None


@dataclass(frozen=True, slots=True)
class CfdFlowMetrics:
    """Pre-run dimensional estimates derived from one velocity boundary."""

    reynolds_number: float
    estimated_max_cfl: float
    hydraulic_diameter: float
    minimum_edge_length: float
    peak_velocity: float
    estimated_mean_velocity: float
    recommended_time_step: float
    inlet_profile: str


def _boundary_hydraulic_diameter(
    surface: SurfaceModel,
    boundary_id: int,
) -> float:
    triangles = surface.triangles()[surface.boundary_ids() == boundary_id]
    if not len(triangles):
        raise CfdMetricsError("the velocity boundary contains no surface triangles")

    points = surface.points()
    corners = points[triangles]
    area = (
        0.5
        * np.linalg.norm(
            np.cross(
                corners[:, 1] - corners[:, 0],
                corners[:, 2] - corners[:, 0],
            ),
            axis=1,
        ).sum()
    )
    edges = np.concatenate(
        (
            triangles[:, (0, 1)],
            triangles[:, (1, 2)],
            triangles[:, (2, 0)],
        )
    )
    edges.sort(axis=1)
    unique_edges, counts = np.unique(edges, axis=0, return_counts=True)
    rim_edges = unique_edges[counts == 1]
    if not len(rim_edges):
        raise CfdMetricsError("the velocity boundary has no measurable perimeter")
    perimeter = np.linalg.norm(
        points[rim_edges[:, 0]] - points[rim_edges[:, 1]],
        axis=1,
    ).sum()
    if not math.isfinite(area) or not math.isfinite(perimeter):
        raise CfdMetricsError("the velocity boundary geometry is not finite")
    if area <= 0.0 or perimeter <= 0.0:
        raise CfdMetricsError("the velocity boundary geometry is degenerate")
    return float(4.0 * area / perimeter)


def estimate_cfd_flow_metrics(
    surface: SurfaceModel,
    setup: CfdSetup,
    minimum_edge_length: float | None,
) -> CfdFlowMetrics:
    """Estimate Reynolds and maximum CFL numbers before a CFD run."""

    if minimum_edge_length is None:
        raise CfdMetricsError("the current mesh does not include an edge-size metric")
    if not math.isfinite(minimum_edge_length) or minimum_edge_length <= 0.0:
        raise CfdMetricsError("the current mesh edge size is invalid")

    inlets = [
        condition
        for condition in setup.boundary_conditions
        if (
            condition.kind is CfdBoundaryConditionKind.VELOCITY_INLET
            and condition.value > 0.0
        )
    ]
    if len(inlets) != 1:
        raise CfdMetricsError("set one positive velocity boundary")
    inlet = inlets[0]
    if inlet.boundary_id not in surface.boundaries:
        raise CfdMetricsError("the velocity boundary does not exist on the surface")

    length_scale = _LENGTH_SCALES[surface.length_unit]
    hydraulic_diameter = (
        _boundary_hydraulic_diameter(surface, inlet.boundary_id) * length_scale
    )
    edge_length = float(minimum_edge_length) * length_scale
    peak_velocity = inlet.value
    mean_velocity = 0.5 * peak_velocity if inlet.profile == "poisson" else peak_velocity
    reynolds_number = (
        setup.density * mean_velocity * hydraulic_diameter / setup.dynamic_viscosity
    )
    estimated_max_cfl = peak_velocity * setup.time_step / edge_length
    recommended_time_step = edge_length / peak_velocity
    return CfdFlowMetrics(
        reynolds_number=reynolds_number,
        estimated_max_cfl=estimated_max_cfl,
        hydraulic_diameter=hydraulic_diameter,
        minimum_edge_length=edge_length,
        peak_velocity=peak_velocity,
        estimated_mean_velocity=mean_velocity,
        recommended_time_step=recommended_time_step,
        inlet_profile=inlet.profile,
    )
