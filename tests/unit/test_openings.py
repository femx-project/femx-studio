"""Opening loop detection tests."""

import math

import numpy as np
import pytest

from femx_studio.processing import OpeningDetectionError, detect_openings
from tests.helpers import (
    capped_cylinder_surface,
    cylinder_surface,
    open_cylinder_surface,
    surface_from_triangles,
)


def test_closed_surface_has_no_openings() -> None:
    assert detect_openings(capped_cylinder_surface()) == ()


def test_detects_and_orders_both_open_cylinder_ends() -> None:
    resolution = 24
    loops = detect_openings(open_cylinder_surface(resolution=resolution))

    assert len(loops) == 2
    assert [loop.num_edges for loop in loops] == [resolution, resolution]
    assert sorted(loop.centroid[2] for loop in loops) == pytest.approx([0.0, 2.0])
    expected_perimeter = 2.0 * resolution * math.sin(math.pi / resolution)
    expected_area = 0.5 * resolution * math.sin(2.0 * math.pi / resolution)
    for loop in loops:
        assert loop.perimeter == pytest.approx(expected_perimeter)
        assert loop.approximate_area == pytest.approx(expected_area)
        assert np.linalg.norm(loop.plane_normal) == pytest.approx(1.0)


def test_detects_single_open_end() -> None:
    surface = cylinder_surface(cap_bottom=True, cap_top=False)

    loops = detect_openings(surface)

    assert len(loops) == 1
    assert loops[0].centroid[2] == pytest.approx(2.0)


def test_rejects_non_manifold_surface() -> None:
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

    with pytest.raises(OpeningDetectionError, match="non-manifold"):
        detect_openings(surface)
