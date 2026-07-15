"""GUI-independent VTK surface processing."""

from .capping import CapGenerationError, CapResult, cap_openings
from .cutting import PlaneCutResult, SurfaceCutError, cut_surface_with_plane
from .openings import OpeningDetectionError, OpeningLoop, detect_openings
from .ply import PlyLoadError, load_ply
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
    "PlaneCutResult",
    "OpeningDetectionError",
    "OpeningLoop",
    "PlyLoadError",
    "StlLoadError",
    "SurfaceSummary",
    "SurfaceCutError",
    "SurfaceValidationReport",
    "build_edge_topology",
    "cap_openings",
    "cut_surface_with_plane",
    "detect_openings",
    "load_ply",
    "load_stl",
    "summarize_surface",
    "validate_surface",
]
