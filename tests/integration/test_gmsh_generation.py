"""Vertical slice from a labeled VTK surface to femx mesh loading."""

from pathlib import Path

from femx_studio.integration import validate_femx_mesh
from femx_studio.meshing import MeshOptions, generate_mesh
from tests.helpers import capped_cylinder_surface


def test_generates_labeled_tetrahedral_mesh_readable_by_femx(
    tmp_path: Path,
) -> None:
    surface = capped_cylinder_surface(resolution=24)
    output = tmp_path / "vessel.msh"

    generated = generate_mesh(surface, output, MeshOptions(target_size=0.4))

    assert generated.output_path == output.resolve()
    assert generated.num_nodes > surface.num_points
    assert generated.num_tetrahedra > 0
    assert generated.boundary_element_counts == {
        "wall": 48,
        "inlet": 24,
        "outlet": 24,
    }
    assert generated.boundary_physical_tags == {
        "wall": 1,
        "inlet": 2,
        "outlet": 3,
    }
    assert generated.volume_physical_tag == 1

    header = output.read_text(encoding="utf-8").splitlines()[:12]
    assert header[:3] == ["$MeshFormat", "4.1 0 8", "$EndMeshFormat"]
    assert "$PhysicalNames" in header

    loaded = validate_femx_mesh(output, ("wall", "inlet", "outlet"))

    assert loaded.dimension == 3
    assert loaded.num_nodes == generated.num_nodes
    assert loaded.num_elements == generated.num_tetrahedra
    assert loaded.boundary_element_counts == generated.boundary_element_counts
    assert (3, 1, "fluid") in loaded.physical_names
