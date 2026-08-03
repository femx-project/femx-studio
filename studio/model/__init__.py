"""Domain models shared by processing, meshing and GUI layers."""

from .boundary import Boundary, BoundarySource
from .cfd import (
    CfdBoundaryCondition,
    CfdBoundaryConditionKind,
    CfdFlowMetrics,
    CfdMetricsError,
    CfdSetup,
    SolverOption,
    estimate_cfd_flow_metrics,
    petsc_options_arguments,
)
from .geometry_history import GeometryRevision
from .surface import BOUNDARY_ID_ARRAY_NAME, SurfaceModel, SurfaceModelError

__all__ = [
    "BOUNDARY_ID_ARRAY_NAME",
    "Boundary",
    "BoundarySource",
    "CfdBoundaryCondition",
    "CfdBoundaryConditionKind",
    "CfdFlowMetrics",
    "CfdMetricsError",
    "CfdSetup",
    "GeometryRevision",
    "SolverOption",
    "SurfaceModel",
    "SurfaceModelError",
    "estimate_cfd_flow_metrics",
    "petsc_options_arguments",
]
