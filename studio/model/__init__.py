"""Domain models shared by processing, meshing and GUI layers."""

from .boundary import Boundary, BoundarySource, BoundaryType
from .surface import BOUNDARY_ID_ARRAY_NAME, SurfaceModel, SurfaceModelError

__all__ = [
    "BOUNDARY_ID_ARRAY_NAME",
    "Boundary",
    "BoundarySource",
    "BoundaryType",
    "SurfaceModel",
    "SurfaceModelError",
]
