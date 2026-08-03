"""Import an existing labeled Gmsh volume mesh for Studio CFD."""

from pathlib import Path

from studio.meshing import MeshOptions, generate_mesh, load_gmsh_mesh
from studio.model import BoundarySource
from studio.processing import validate_surface
from tests.helpers import capped_cylinder_surface


def test_imports_tetrahedra_and_physical_surface_names(
    tmp_path: Path,
) -> None:
    source_surface = capped_cylinder_surface(resolution=16)
    path = tmp_path / "labeled.msh"
    generated = generate_mesh(
        source_surface,
        path,
        MeshOptions(target_size=0.4),
    )

    imported = load_gmsh_mesh(path, "cm")

    assert imported.summary.output_path == path.resolve()
    assert imported.summary.num_tetrahedra == generated.num_tetrahedra
    assert imported.summary.minimum_edge_length == generated.minimum_edge_length
    assert imported.summary.boundary_element_counts == (
        generated.boundary_element_counts
    )
    assert imported.summary.boundary_physical_tags == {
        "wall": 1,
        "inlet": 2,
        "outlet": 3,
    }
    assert {boundary.name for boundary in imported.surface.boundaries.values()} == {
        "wall",
        "inlet",
        "outlet",
    }
    assert all(
        boundary.source is BoundarySource.IMPORTED_SURFACE
        for boundary in imported.surface.boundaries.values()
    )
    assert imported.surface.length_unit == "cm"
    assert validate_surface(imported.surface).is_valid_for_meshing


def test_imports_gmsh_in_meters_by_default(tmp_path: Path) -> None:
    path = tmp_path / "labeled.msh"
    generate_mesh(
        capped_cylinder_surface(resolution=12),
        path,
        MeshOptions(target_size=0.4),
    )

    imported = load_gmsh_mesh(path)

    assert imported.surface.length_unit == "m"
