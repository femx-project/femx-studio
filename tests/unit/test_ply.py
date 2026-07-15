"""PLY import tests."""

from pathlib import Path

import pytest
from vtk import vtkCellArray, vtkPLYWriter, vtkPoints, vtkPolyData

from femx_studio.processing import PlyLoadError, load_ply, summarize_surface
from tests.helpers import capped_cylinder_surface


@pytest.mark.parametrize("binary", [False, True])
def test_loads_ascii_and_binary_ply_as_wall(tmp_path: Path,
                                            binary: bool
    ) -> None:
    source = capped_cylinder_surface(resolution=12)
    path = tmp_path / ("cylinder-binary.ply" if binary else "cylinder-ascii.ply")
    writer = vtkPLYWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(source.poly_data)
    if binary:
        writer.SetFileTypeToBinary()
    else:
        writer.SetFileTypeToASCII()
    assert writer.Write() == 1

    loaded = load_ply(path, length_unit="m")
    summary = summarize_surface(loaded)

    assert loaded.num_points == source.num_points
    assert loaded.num_triangles == source.num_triangles
    assert set(loaded.boundary_ids()) == {0}
    assert loaded.boundaries[0].name == "wall"
    assert summary.dimensions == pytest.approx((2.0, 2.0, 2.0))
    assert summary.surface_area > 0.0
    assert summary.length_unit == "m"


def test_triangulates_polygon_faces(tmp_path: Path) -> None:
    points = vtkPoints()
    points.InsertNextPoint(0.0, 0.0, 0.0)
    points.InsertNextPoint(1.0, 0.0, 0.0)
    points.InsertNextPoint(1.0, 1.0, 0.0)
    points.InsertNextPoint(0.0, 1.0, 0.0)
    polygons = vtkCellArray()
    polygons.InsertNextCell(4, (0, 1, 2, 3))
    poly_data = vtkPolyData()
    poly_data.SetPoints(points)
    poly_data.SetPolys(polygons)

    path = tmp_path / "quad.ply"
    writer = vtkPLYWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(poly_data)
    writer.SetFileTypeToASCII()
    assert writer.Write() == 1

    loaded = load_ply(path)

    assert loaded.num_points == 4
    assert loaded.num_triangles == 2
    assert loaded.triangles().shape == (2, 3)


def test_rejects_missing_ply(tmp_path: Path) -> None:
    with pytest.raises(PlyLoadError, match="does not exist"):
        load_ply(tmp_path / "missing.ply")
