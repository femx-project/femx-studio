"""STL import, opening capping, Gmsh generation and femx readback."""

from pathlib import Path

from vtk import vtkSTLWriter

from femx_studio.integration import validate_femx_mesh
from femx_studio.meshing import MeshOptions, generate_mesh
from femx_studio.processing import cap_openings, load_stl
from tests.helpers import open_cylinder_surface


def test_open_stl_can_be_capped_meshed_and_loaded_by_femx(tmp_path: Path) -> None:
    input_path = tmp_path / "open-cylinder.stl"
    writer = vtkSTLWriter()
    writer.SetFileName(str(input_path))
    writer.SetFileTypeToBinary()
    writer.SetInputData(open_cylinder_surface(resolution=24).poly_data)
    assert writer.Write() == 1

    imported = load_stl(input_path, length_unit="m")
    capped = cap_openings(imported, boundary_names=("inlet", "outlet"))
    output_path = tmp_path / "vessel.msh"
    generated = generate_mesh(
        capped.surface,
        output_path,
        MeshOptions(target_size=0.4),
    )
    loaded = validate_femx_mesh(output_path, ("wall", "inlet", "outlet"))

    assert capped.validation.is_valid_for_meshing
    assert generated.boundary_element_counts == {
        "wall": 48,
        "inlet": capped.cap_triangle_counts[capped.created_boundary_ids[0]],
        "outlet": capped.cap_triangle_counts[capped.created_boundary_ids[1]],
    }
    assert generated.boundary_element_counts["inlet"] > 22
    assert generated.boundary_element_counts["outlet"] > 22
    assert loaded.boundary_element_counts == generated.boundary_element_counts
