"""GUI-independent VTK surface processing."""

from .capping import CapGenerationError, CapResult, cap_openings
from .cutting import (
    PlaneCutCandidate,
    PlaneCutResult,
    SurfaceCutError,
    cut_surface_with_plane,
    plane_cut_candidates,
)
from .openings import OpeningDetectionError, OpeningLoop, detect_openings
from .ply import PlyLoadError, load_ply
from .remeshing import (
    SurfaceRemeshError,
    SurfaceRemeshResult,
    estimate_surface_target_size,
    remesh_surface,
)
from .stl import StlLoadError, SurfaceSummary, load_stl, summarize_surface
from .validation import (
    EdgeTopology,
    SurfaceValidationReport,
    build_edge_topology,
    validate_surface,
)

__all__ = [
    "EdgeTopology",
    "CapGenerationError",
    "CapResult",
    "PlaneCutCandidate",
    "PlaneCutResult",
    "OpeningDetectionError",
    "OpeningLoop",
    "PlyLoadError",
    "StlLoadError",
    "SurfaceSummary",
    "SurfaceCutError",
    "SurfaceRemeshError",
    "SurfaceRemeshResult",
    "SurfaceValidationReport",
    "build_edge_topology",
    "cap_openings",
    "cut_surface_with_plane",
    "detect_openings",
    "estimate_surface_target_size",
    "load_ply",
    "load_stl",
    "plane_cut_candidates",
    "remesh_surface",
    "summarize_surface",
    "validate_surface",
]
