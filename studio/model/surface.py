"""Validated VTK surface model with per-triangle boundary labels."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np
from vtk import vtkPolyData
from vtk.util.numpy_support import vtk_to_numpy

from .boundary import Boundary


BOUNDARY_ID_ARRAY_NAME = "boundary_id"
SUPPORTED_LENGTH_UNITS = frozenset({"mm", "cm", "m"})


class SurfaceModelError(ValueError):
    """Raised when a surface violates the femx-studio data contract."""


@dataclass(slots=True)
class SurfaceModel:
    """A triangular surface and stable boundary metadata.

    ``poly_data`` owns the coordinates, triangles and the cell-data array named
    ``boundary_id``. The metadata mapping must describe exactly the IDs used by
    the triangles.
    """

    poly_data: vtkPolyData
    boundaries: Mapping[int, Boundary]
    length_unit: str = "m"

    def __post_init__(self) -> None:
        self.boundaries = dict(self.boundaries)
        self.validate()

    @property
    def num_points(self) -> int:
        return self.poly_data.GetNumberOfPoints()

    @property
    def num_triangles(self) -> int:
        return self.poly_data.GetNumberOfPolys()

    def points(self) -> np.ndarray:
        """Return an ``N x 3`` view of the surface coordinates."""

        return np.asarray(
            vtk_to_numpy(self.poly_data.GetPoints().GetData()), dtype=float
        )

    def triangles(self) -> np.ndarray:
        """Return an ``M x 3`` view of triangle point indices."""

        polys = self.poly_data.GetPolys()
        offsets = np.asarray(vtk_to_numpy(polys.GetOffsetsArray()), dtype=np.int64)
        connectivity = np.asarray(
            vtk_to_numpy(polys.GetConnectivityArray()), dtype=np.int64
        )
        counts = np.diff(offsets)
        if counts.size and np.any(counts != 3):
            raise SurfaceModelError("surface contains non-triangle polygons")
        return connectivity.reshape((-1, 3))

    def boundary_ids(self) -> np.ndarray:
        """Return the per-triangle boundary IDs."""

        array = self.poly_data.GetCellData().GetArray(BOUNDARY_ID_ARRAY_NAME)
        if array is None:
            raise SurfaceModelError(
                f"surface cell data is missing '{BOUNDARY_ID_ARRAY_NAME}'"
            )
        return np.asarray(vtk_to_numpy(array), dtype=np.int64)

    def validate(self) -> None:
        """Validate the in-memory surface data contract."""

        if not isinstance(self.poly_data, vtkPolyData):
            raise SurfaceModelError("poly_data must be vtkPolyData")
        if self.length_unit not in SUPPORTED_LENGTH_UNITS:
            raise SurfaceModelError("length_unit must be one of: mm, cm, m")
        if self.num_points == 0 or self.num_triangles == 0:
            raise SurfaceModelError("surface must contain points and triangles")
        if (
            self.poly_data.GetNumberOfVerts()
            or self.poly_data.GetNumberOfLines()
            or self.poly_data.GetNumberOfStrips()
            or self.poly_data.GetNumberOfCells() != self.num_triangles
        ):
            raise SurfaceModelError("surface must contain triangle polygons only")

        points = self.points()
        if points.shape != (self.num_points, 3) or not np.all(np.isfinite(points)):
            raise SurfaceModelError("surface points must be finite 3D coordinates")

        triangles = self.triangles()
        if triangles.shape != (self.num_triangles, 3):
            raise SurfaceModelError("surface contains invalid triangle connectivity")
        if np.any(triangles < 0) or np.any(triangles >= self.num_points):
            raise SurfaceModelError("triangle references an invalid point index")

        boundary_ids = self.boundary_ids()
        if boundary_ids.shape != (self.num_triangles,):
            raise SurfaceModelError("boundary_id must contain one value per triangle")
        if np.any(boundary_ids < 0):
            raise SurfaceModelError("boundary_id values must be nonnegative")

        used_ids = {int(value) for value in np.unique(boundary_ids)}
        metadata_ids = set(self.boundaries)
        if used_ids != metadata_ids:
            raise SurfaceModelError(
                "boundary metadata IDs must exactly match the surface boundary_id values"
            )
        if any(
            key != boundary.boundary_id for key, boundary in self.boundaries.items()
        ):
            raise SurfaceModelError(
                "boundary metadata key and boundary_id do not match"
            )

        names = [boundary.name for boundary in self.boundaries.values()]
        if len(names) != len(set(names)):
            raise SurfaceModelError("boundary names must be unique")
