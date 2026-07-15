"""Opening cap generation tests."""

import numpy as np
import pytest

from femx_studio.model import BoundarySource, BoundaryType
from femx_studio.processing import CapGenerationError, cap_openings, detect_openings
from tests.helpers import capped_cylinder_surface, cylinder_surface, open_cylinder_surface


def test_caps_both_open_ends_with_separate_boundaries() -> None:
    original = open_cylinder_surface(resolution=24)

    result = cap_openings(original)

    assert original.num_triangles == 48
    assert len(detect_openings(original)) == 2
    assert result.created_boundary_ids == (1, 2)
    assert result.cap_triangle_counts == {1: 22, 2: 22}
    assert result.surface.num_points == original.num_points
    assert result.surface.num_triangles == 92
    assert result.validation.is_watertight
    assert result.validation.is_valid_for_meshing
    assert detect_openings(result.surface) == ()
    assert np.count_nonzero(result.surface.boundary_ids() == 0) == 48
    assert np.count_nonzero(result.surface.boundary_ids() == 1) == 22
    assert np.count_nonzero(result.surface.boundary_ids() == 2) == 22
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


def test_closed_surface_is_returned_without_new_boundaries() -> None:
    original = capped_cylinder_surface()

    result = cap_openings(original)

    assert result.surface is original
    assert result.created_boundary_ids == ()
    assert result.cap_triangle_counts == {}
    assert result.validation.is_valid_for_meshing


def test_assigns_a_source_to_each_created_boundary() -> None:
    original = open_cylinder_surface()

    result = cap_openings(
        original,
        boundary_sources=(BoundarySource.ORIGINAL_OPENING, BoundarySource.CUT),
    )

    assert result.surface.boundaries[1].source is BoundarySource.ORIGINAL_OPENING
    assert result.surface.boundaries[2].source is BoundarySource.CUT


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
