"""Read PLY files into the femx-studio surface data contract."""

from __future__ import annotations

from pathlib import Path

from vtk import vtkCleanPolyData, vtkIntArray, vtkPLYReader, vtkPolyData, vtkTriangleFilter

from femx_studio.model import Boundary, BoundarySource, BoundaryType, SurfaceModel


class PlyLoadError(RuntimeError):
    """Raised when a PLY cannot be converted to a triangular surface."""


def _read_poly_data(path: Path) -> vtkPolyData:
    reader = vtkPLYReader()
    reader.SetFileName(str(path))

    # PLY permits polygonal faces. Normalize them to the triangular surface
    # representation used by the rest of femx-studio.
    triangles = vtkTriangleFilter()
    triangles.SetInputConnection(reader.GetOutputPort())
    triangles.PassVertsOff()
    triangles.PassLinesOff()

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


def load_ply(path: str | Path,
             length_unit: str = "mm"
    ) -> SurfaceModel:
    """Load an ASCII or binary PLY and label every triangle as ``wall``."""

    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise PlyLoadError(f"PLY file does not exist: {source}")

    try:
        poly_data = _read_poly_data(source)
    except Exception as error:
        raise PlyLoadError(f"failed to read PLY '{source}': {error}") from error

    if poly_data.GetNumberOfPoints() == 0 or poly_data.GetNumberOfPolys() == 0:
        raise PlyLoadError(f"PLY contains no polygon surface: {source}")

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
        raise PlyLoadError(f"invalid PLY surface '{source}': {error}") from error
