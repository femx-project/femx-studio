"""Opening cap generation tests."""

import numpy as np
import pytest

from studio.model import BoundarySource, BoundaryType
from studio.processing import (
    CapGenerationError,
    OpeningLoop,
    cap_openings,
    detect_openings,
)
from studio.processing.capping import (
    _cap_target_size,
    _repair_degenerate_cap_triangles,
    _triangulate_loop,
)
from tests.helpers import (
    capped_cylinder_surface,
    cylinder_surface,
    open_cylinder_surface,
    surface_from_triangles,
)


def test_caps_both_open_ends_with_separate_boundaries() -> None:
    original = open_cylinder_surface(resolution=24)

    result = cap_openings(original)

    assert original.num_triangles == 48
    assert len(detect_openings(original)) == 2
    assert result.created_boundary_ids == (1, 2)
    assert result.surface.boundaries[1].color == pytest.approx((0.90, 0.55, 0.55))
    assert result.surface.boundaries[2].color == pytest.approx((0.50, 0.68, 0.91))
    assert set(result.cap_triangle_counts) == {1, 2}
    assert all(count > 22 for count in result.cap_triangle_counts.values())
    assert result.surface.num_points > original.num_points
    assert np.array_equal(
        result.surface.points()[: original.num_points],
        original.points(),
    )
    assert result.surface.num_triangles == (
        original.num_triangles + sum(result.cap_triangle_counts.values())
    )
    assert result.validation.is_watertight
    assert result.validation.is_valid_for_meshing
    assert detect_openings(result.surface) == ()
    assert np.count_nonzero(result.surface.boundary_ids() == 0) == 48
    assert np.count_nonzero(result.surface.boundary_ids() == 1) == (
        result.cap_triangle_counts[1]
    )
    assert np.count_nonzero(result.surface.boundary_ids() == 2) == (
        result.cap_triangle_counts[2]
    )
    assert result.surface.boundaries[1].name == "boundary_1"
    assert result.surface.boundaries[2].name == "boundary_2"
    assert result.surface.boundaries[1].kind is BoundaryType.OTHER
    assert result.surface.boundaries[1].source is BoundarySource.ORIGINAL_OPENING


def test_caps_one_remaining_end_and_preserves_existing_boundary() -> None:
    original = cylinder_surface(resolution=12, cap_bottom=True, cap_top=False)

    result = cap_openings(original, boundary_names=("outlet",))

    assert result.created_boundary_ids == (2,)
    assert result.surface.boundaries[1].name == "inlet"
    assert result.surface.boundaries[2].name == "outlet"
    assert result.validation.is_watertight
    assert result.validation.is_valid_for_meshing


def test_cap_target_size_controls_interior_mesh_density() -> None:
    original = open_cylinder_surface(resolution=12)

    coarse = cap_openings(original, target_size=0.8)
    fine = cap_openings(original, target_size=0.25)

    assert fine.surface.num_points > coarse.surface.num_points
    assert fine.surface.num_triangles > coarse.surface.num_triangles
    assert coarse.validation.is_valid_for_meshing
    assert fine.validation.is_valid_for_meshing

    first_cap_id = fine.created_boundary_ids[0]
    first_cap_triangles = fine.surface.triangles()[
        fine.surface.boundary_ids() == first_cap_id
    ]
    interior_triangles = first_cap_triangles[
        np.all(first_cap_triangles >= original.num_points, axis=1)
    ]
    corners = fine.surface.points()[interior_triangles]
    interior_edge_lengths = np.concatenate(
        (
            np.linalg.norm(corners[:, 1] - corners[:, 0], axis=1),
            np.linalg.norm(corners[:, 2] - corners[:, 1], axis=1),
            np.linalg.norm(corners[:, 0] - corners[:, 2], axis=1),
        )
    )
    assert np.median(interior_edge_lengths) == pytest.approx(0.25, rel=0.15)


def test_automatic_target_size_uses_wall_ring_beyond_cut_slivers() -> None:
    resolution = 12
    points: list[tuple[float, float, float]] = []
    for z_coordinate in (0.0, 0.02, 1.02):
        for index in range(resolution):
            angle = 2.0 * np.pi * index / resolution
            points.append((np.cos(angle), np.sin(angle), z_coordinate))

    triangles: list[tuple[int, int, int]] = []
    for ring in range(2):
        first_ring = ring * resolution
        second_ring = (ring + 1) * resolution
        for index in range(resolution):
            following = (index + 1) % resolution
            triangles.extend(
                (
                    (
                        first_ring + index,
                        first_ring + following,
                        second_ring + index,
                    ),
                    (
                        first_ring + following,
                        second_ring + following,
                        second_ring + index,
                    ),
                )
            )

    surface = surface_from_triangles(points, triangles)
    opening = min(detect_openings(surface), key=lambda item: item.centroid[2])
    first_ring_triangles = np.asarray(triangles[: 2 * resolution])
    second_ring_triangles = np.asarray(triangles[2 * resolution :])

    def median_equivalent_edge(triangle_ids: np.ndarray) -> float:
        corners = surface.points()[triangle_ids]
        double_areas = np.linalg.norm(
            np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]),
            axis=1,
        )
        return float(np.median(np.sqrt(2.0 * double_areas / np.sqrt(3.0))))

    target_size = _cap_target_size(surface, opening, None)

    assert target_size == pytest.approx(median_equivalent_edge(second_ring_triangles))
    assert target_size > 5.0 * median_equivalent_edge(first_ring_triangles)


@pytest.mark.parametrize("target_size", (0.0, -1.0, float("nan")))
def test_rejects_invalid_cap_target_size(target_size: float) -> None:
    with pytest.raises(CapGenerationError, match="target size"):
        cap_openings(open_cylinder_surface(), target_size=target_size)


def test_closed_surface_is_returned_without_new_boundaries() -> None:
    original = capped_cylinder_surface()

    result = cap_openings(original)

    assert result.surface is original
    assert result.created_boundary_ids == ()
    assert result.cap_triangle_counts == {}
    assert result.validation.is_valid_for_meshing


def test_triangulation_revisits_ear_choice_for_thin_loop() -> None:
    xz_coordinates = (
        (0.0, 0.0),
        (2.382738751141e-5, 2.595590625962e-5),
        (9.439449625093e-5, 1.032680370319e-4),
        (9.638023273438e-5, 1.054432401691e-4),
        (9.702699888734e-5, 1.061546697428e-4),
    )
    surface = surface_from_triangles(
        [(x, 0.0, z) for x, z in xz_coordinates],
        [(0, 1, 2)],
    )
    opening = OpeningLoop(
        point_ids=tuple(range(5)),
        perimeter=0.0,
        approximate_area=1.0,
        centroid=(0.0, 0.0, 0.0),
        plane_normal=(0.0, 1.0, 0.0),
    )

    triangles = _triangulate_loop(surface, opening)
    coordinates = surface.points()[triangles]
    double_areas = np.linalg.norm(
        np.cross(
            coordinates[:, 1] - coordinates[:, 0],
            coordinates[:, 2] - coordinates[:, 0],
        ),
        axis=1,
    )

    assert len(triangles) == 3
    assert np.all(double_areas > 2.0 * np.finfo(float).eps * 100.0)


def test_repairs_nearly_collinear_gmsh_rim_ear_by_flipping_diagonal() -> None:
    surface = surface_from_triangles(
        [
            (0.0, 0.0, 0.0),
            (1.0e-6, 0.0, 0.0),
            (2.0e-6, 3.0e-8, 0.0),
            (0.0, 1.0, 0.0),
        ],
        [(0, 2, 3)],
    )
    opening = OpeningLoop(
        point_ids=(0, 1, 2),
        perimeter=0.0,
        approximate_area=1.0,
        centroid=(0.0, 0.0, 0.0),
        plane_normal=(0.0, 0.0, 1.0),
    )
    interior_points = np.asarray(((1.0e-6, 1.0e-4, 0.0),))
    triangles = np.asarray(((0, 1, 2), (0, 2, 4)), dtype=np.int64)

    repaired = _repair_degenerate_cap_triangles(
        surface,
        opening,
        interior_points,
        triangles,
        surface.num_points,
    )

    points = np.vstack((surface.points(), interior_points))
    corners = points[repaired]
    double_areas = np.linalg.norm(
        np.cross(
            corners[:, 1] - corners[:, 0],
            corners[:, 2] - corners[:, 0],
        ),
        axis=1,
    )
    assert {tuple(sorted(triangle)) for triangle in repaired} == {
        (1, 2, 4),
        (0, 1, 4),
    }
    assert np.all(double_areas > 2.0 * np.finfo(float).eps * 100.0)


def test_assigns_a_source_to_each_created_boundary() -> None:
    original = open_cylinder_surface()

    result = cap_openings(
        original,
        boundary_sources=(BoundarySource.ORIGINAL_OPENING, BoundarySource.CUT),
    )

    assert result.surface.boundaries[1].source is BoundarySource.ORIGINAL_OPENING
    assert result.surface.boundaries[2].source is BoundarySource.CUT
    assert result.surface.boundaries[1].color == pytest.approx((0.90, 0.55, 0.55))
    assert result.surface.boundaries[2].color == pytest.approx((0.50, 0.68, 0.91))


def test_rejects_mismatched_boundary_sources() -> None:
    original = open_cylinder_surface()

    with pytest.raises(CapGenerationError, match="boundary_sources"):
        cap_openings(original, boundary_sources=(BoundarySource.CUT,))


def test_rejects_duplicate_opening_selection() -> None:
    original = open_cylinder_surface()
    opening = detect_openings(original)[0]

    with pytest.raises(CapGenerationError, match="overlap"):
        cap_openings(original, (opening, opening))


def test_rejects_duplicate_boundary_name() -> None:
    original = cylinder_surface(cap_bottom=True, cap_top=False)

    with pytest.raises(CapGenerationError, match="unique"):
        cap_openings(original, boundary_names=("inlet",))
