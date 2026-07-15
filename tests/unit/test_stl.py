"""STL import and summary tests."""

from pathlib import Path

import pytest
from vtk import vtkSTLWriter

from femx_studio.processing import StlLoadError, load_stl, summarize_surface
from tests.helpers import capped_cylinder_surface


@pytest.mark.parametrize("binary", [False, True])
def test_loads_ascii_and_binary_stl_as_wall(tmp_path: Path,
                                            binary: bool
    ) -> None:
    source = capped_cylinder_surface(resolution=12)
    path = tmp_path / ("cylinder-binary.stl" if binary else "cylinder-ascii.stl")
    writer = vtkSTLWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(source.poly_data)
    if binary:
        writer.SetFileTypeToBinary()
    else:
        writer.SetFileTypeToASCII()
    assert writer.Write() == 1

    loaded = load_stl(path, length_unit="m")
    summary = summarize_surface(loaded)

    assert loaded.num_points == source.num_points
    assert loaded.num_triangles == source.num_triangles
    assert set(loaded.boundary_ids()) == {0}
    assert loaded.boundaries[0].name == "wall"
    assert summary.dimensions == pytest.approx((2.0, 2.0, 2.0))
    assert summary.surface_area > 0.0
    assert summary.length_unit == "m"


def test_rejects_missing_stl(tmp_path: Path) -> None:
    with pytest.raises(StlLoadError, match="does not exist"):
        load_stl(tmp_path / "missing.stl")
