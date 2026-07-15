"""Read STL files into the femx-studio surface data contract."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from vtk import vtkCleanPolyData, vtkIntArray, vtkPolyData, vtkSTLReader, vtkTriangleFilter

from femx_studio.model import Boundary, BoundarySource, BoundaryType, SurfaceModel


class StlLoadError(RuntimeError):
    """Raised when an STL cannot be converted to a triangular surface."""


@dataclass(frozen=True, slots=True)
class SurfaceSummary:
    """Basic geometric information shown after importing a surface."""

    num_points: int
    num_triangles: int
    bounds: tuple[float, float, float, float, float, float]
    dimensions: tuple[float, float, float]
    surface_area: float
    length_unit: str


def _read_poly_data(path: Path) -> vtkPolyData:
    reader = vtkSTLReader()
    reader.SetFileName(str(path))
    reader.MergingOn()

    triangles = vtkTriangleFilter()
    triangles.SetInputConnection(reader.GetOutputPort())
    triangles.PassVertsOff()
    triangles.PassLinesOff()

    # A zero tolerance merges only coincident coordinates. Conversion of
    # degenerate polygons is disabled so validation can report them explicitly.
    clean = vtkCleanPolyData()
    clean.SetInputConnection(triangles.GetOutputPort())
    clean.SetTolerance(0.0)
    clean.PointMergingOn()
    clean.ConvertLinesToPointsOff()
    clean.ConvertPolysToLinesOff()
    clean.ConvertStripsToPolysOff()
    clean.Update()

    output = vtkPolyData()
    output.DeepCopy(clean.GetOutput())
    return output


def load_stl(path: str | Path,
             length_unit: str = "mm"
    ) -> SurfaceModel:
    """Load an ASCII or binary STL and label every triangle as ``wall``."""

    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise StlLoadError(f"STL file does not exist: {source}")

    try:
        poly_data = _read_poly_data(source)
    except Exception as error:
        raise StlLoadError(f"failed to read STL '{source}': {error}") from error

    if poly_data.GetNumberOfPoints() == 0 or poly_data.GetNumberOfPolys() == 0:
        raise StlLoadError(f"STL contains no triangle surface: {source}")

    boundary_ids = vtkIntArray()
    boundary_ids.SetName("boundary_id")
    boundary_ids.SetNumberOfTuples(poly_data.GetNumberOfPolys())
    boundary_ids.Fill(0)
    poly_data.GetCellData().AddArray(boundary_ids)

    try:
        return SurfaceModel(
            poly_data=poly_data,
            boundaries={
                0: Boundary(
                    boundary_id=0,
                    name="wall",
                    kind=BoundaryType.WALL,
                    source=BoundarySource.WALL,
                )
            },
            length_unit=length_unit,
        )
    except ValueError as error:
        raise StlLoadError(f"invalid STL surface '{source}': {error}") from error


def summarize_surface(surface: SurfaceModel) -> SurfaceSummary:
    """Calculate dimensions and triangle area for a surface model."""

    surface.validate()
    points = surface.points()
    triangles = surface.triangles()
    corners = points[triangles]
    cross_products = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    area = 0.5 * np.linalg.norm(cross_products, axis=1).sum()
    bounds = tuple(float(value) for value in surface.poly_data.GetBounds())
    dimensions = (
        bounds[1] - bounds[0],
        bounds[3] - bounds[2],
        bounds[5] - bounds[4],
    )
    return SurfaceSummary(
        num_points=surface.num_points,
        num_triangles=surface.num_triangles,
        bounds=bounds,
        dimensions=dimensions,
        surface_area=float(area),
        length_unit=surface.length_unit,
    )
