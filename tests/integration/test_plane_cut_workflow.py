"""Plane cut, cap generation, Gmsh generation and femx readback."""

from pathlib import Path

from femx_studio.integration import validate_femx_mesh
from femx_studio.meshing import MeshOptions, generate_mesh
from femx_studio.model import BoundarySource
from femx_studio.processing import (
    cap_openings,
    cut_surface_with_plane,
    detect_openings,
    remesh_surface,
)
from tests.helpers import capped_cylinder_surface


def test_plane_cut_surface_can_be_capped_meshed_and_loaded_by_femx(
    tmp_path: Path,
) -> None:
    cut = cut_surface_with_plane(
        capped_cylinder_surface(resolution=12),
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    openings = detect_openings(cut.surface)
    capped = cap_openings(
        cut.surface,
        openings,
        boundary_names=("inlet",),
        source=BoundarySource.CUT,
    )
    remeshed = remesh_surface(capped.surface, target_size=0.35)
    output_path = tmp_path / "cut-vessel.msh"

    generated = generate_mesh(
        remeshed.surface,
        output_path,
        MeshOptions(target_size=0.4),
    )
    loaded = validate_femx_mesh(output_path, ("wall", "inlet", "outlet"))

    assert len(openings) == 1
    assert capped.validation.is_valid_for_meshing
    assert remeshed.validation.is_valid_for_meshing
    assert set(remeshed.surface.boundary_ids()) == set(capped.surface.boundary_ids())
    assert set(generated.boundary_element_counts) == {"wall", "inlet", "outlet"}
    assert loaded.num_nodes == generated.num_nodes
    assert loaded.num_elements == generated.num_tetrahedra
