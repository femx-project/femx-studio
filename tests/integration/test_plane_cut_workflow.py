"""Plane cutting, capping, remeshing, and Gmsh volume-mesh generation."""

from pathlib import Path

from studio.meshing import MeshOptions, generate_mesh
from studio.model import BoundarySource
from studio.processing import (
    cap_openings,
    cut_surface_with_plane,
    detect_openings,
    remesh_surface,
)
from tests.helpers import capped_cylinder_surface


def test_plane_cut_surface_can_be_capped_remeshed_and_volume_meshed(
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
    assert len(openings) == 1
    assert capped.validation.is_valid_for_meshing
    assert remeshed.validation.is_valid_for_meshing
    assert set(remeshed.surface.boundary_ids()) == set(capped.surface.boundary_ids())
    assert set(generated.boundary_element_counts) == {"wall", "inlet", "outlet"}
