"""Surface topology validation tests."""

from femx_studio.processing import validate_surface
from tests.helpers import (
    capped_cylinder_surface,
    open_cylinder_surface,
    surface_from_triangles,
)


def test_closed_cylinder_is_valid_for_meshing() -> None:
    report = validate_surface(capped_cylinder_surface(resolution=12))

    assert report.num_connected_components == 1
    assert report.num_boundary_edges == 0
    assert report.num_non_manifold_edges == 0
    assert report.num_inconsistently_oriented_edges == 0
    assert report.num_degenerate_triangles == 0
    assert report.num_duplicate_triangles == 0
    assert report.is_watertight
    assert report.is_valid_for_meshing


def test_open_cylinder_reports_two_rim_edge_sets() -> None:
    report = validate_surface(open_cylinder_surface(resolution=12))

    assert report.num_connected_components == 1
    assert report.num_boundary_edges == 24
    assert report.num_non_manifold_edges == 0
    assert not report.is_watertight
    assert not report.is_valid_for_meshing


def test_detects_non_manifold_edge() -> None:
    surface = surface_from_triangles(
        [
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (0.0, -1.0, 0.0),
            (0.0, 0.0, 1.0),
        ],
        [(0, 1, 2), (1, 0, 3), (0, 1, 4)],
    )

    report = validate_surface(surface)

    assert report.num_non_manifold_edges == 1
    assert tuple(report.non_manifold_edges[0]) == (0, 1)
    assert not report.is_valid_for_meshing


def test_detects_degenerate_and_duplicate_triangles() -> None:
    surface = surface_from_triangles(
        [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0)],
        [(0, 1, 2), (2, 1, 0)],
    )

    report = validate_surface(surface)

    assert tuple(report.degenerate_triangle_ids) == (0, 1)
    assert tuple(report.duplicate_triangle_ids) == (0, 1)
    assert not report.is_valid_for_meshing
