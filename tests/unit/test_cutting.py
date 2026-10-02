"""Plane-cutting tests."""

import numpy as np
import pytest
from vtk import (
    vtkCellArray,
    vtkCleanPolyData,
    vtkIntArray,
    vtkPoints,
    vtkPolyData,
    vtkTriangleFilter,
    vtkTubeFilter,
)

from studio.model import (
    Boundary,
    BoundarySource,
    SurfaceModel,
)
from studio.processing import (
    SurfaceCutError,
    cap_openings,
    cut_surface_with_plane,
    detect_openings,
    plane_cut_candidates,
    validate_surface,
)
from tests.helpers import capped_cylinder_surface, surface_from_triangles


def _winding_tube_surface() -> SurfaceModel:
    points = vtkPoints()
    coordinates = (
        (-2.0, 0.0, 0.0),
        (2.0, 2.0, 0.0),
        (-2.0, 4.0, 0.0),
        (2.0, 6.0, 0.0),
        (-2.0, 8.0, 0.0),
    )
    for coordinate in coordinates:
        points.InsertNextPoint(*coordinate)
    lines = vtkCellArray()
    lines.InsertNextCell(len(coordinates), tuple(range(len(coordinates))))
    centerline = vtkPolyData()
    centerline.SetPoints(points)
    centerline.SetLines(lines)

    tube = vtkTubeFilter()
    tube.SetInputData(centerline)
    tube.SetRadius(0.2)
    tube.SetNumberOfSides(12)
    tube.CappingOn()
    triangles = vtkTriangleFilter()
    triangles.SetInputConnection(tube.GetOutputPort())
    clean = vtkCleanPolyData()
    clean.SetInputConnection(triangles.GetOutputPort())
    clean.SetTolerance(0.0)
    clean.Update()

    poly_data = vtkPolyData()
    poly_data.DeepCopy(clean.GetOutput())
    boundary_ids = vtkIntArray()
    boundary_ids.SetName("boundary_id")
    boundary_ids.SetNumberOfTuples(poly_data.GetNumberOfPolys())
    boundary_ids.Fill(0)
    poly_data.GetCellData().AddArray(boundary_ids)
    return SurfaceModel(
        poly_data,
        {
            0: Boundary(
                0,
                "wall",
                BoundarySource.SYNTHETIC,
            )
        },
    )


@pytest.mark.parametrize(
    ("keep_positive", "expected_boundary_ids", "expected_z_bounds"),
    [
        (True, {0, 2}, (1.0, 2.0)),
        (False, {0, 1}, (0.0, 1.0)),
    ],
)
def test_cuts_surface_and_preserves_boundary_labels(
    keep_positive: bool,
    expected_boundary_ids: set[int],
    expected_z_bounds: tuple[float, float],
) -> None:
    source = capped_cylinder_surface(resolution=12)

    result = cut_surface_with_plane(
        source,
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
        keep_positive=keep_positive,
    )

    assert set(result.surface.boundary_ids()) == expected_boundary_ids
    assert set(result.surface.boundaries) == expected_boundary_ids
    assert result.surface.poly_data.GetBounds()[4:] == pytest.approx(expected_z_bounds)
    assert result.validation.num_boundary_edges == 24
    assert result.validation.num_non_manifold_edges == 0
    assert not result.validation.is_valid_for_meshing
    assert source.num_triangles == 48
    assert set(source.boundaries) == {0, 1, 2}


def test_cut_opening_can_be_detected_and_capped() -> None:
    result = cut_surface_with_plane(
        capped_cylinder_surface(resolution=12),
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )

    openings = detect_openings(result.surface)
    capped = cap_openings(result.surface, openings, source=BoundarySource.CUT)

    assert len(openings) == 1
    assert openings[0].centroid[2] == pytest.approx(1.0)
    assert capped.validation.is_valid_for_meshing
    assert capped.surface.boundaries[capped.created_boundary_ids[0]].source is (
        BoundarySource.CUT
    )


def test_rejects_plane_that_does_not_intersect_surface() -> None:
    with pytest.raises(SurfaceCutError, match="does not intersect"):
        cut_surface_with_plane(
            capped_cylinder_surface(resolution=8),
            origin=(0.0, 0.0, 3.0),
            normal=(0.0, 0.0, 1.0),
        )


def test_rejects_zero_normal() -> None:
    with pytest.raises(SurfaceCutError, match="must not be zero"):
        cut_surface_with_plane(
            capped_cylinder_surface(resolution=8),
            origin=(0.0, 0.0, 1.0),
            normal=(0.0, 0.0, 0.0),
        )


def test_invalid_cut_error_reports_topology_counts(monkeypatch) -> None:
    source = capped_cylinder_surface(resolution=8)
    report = validate_surface(source)
    invalid_report = type(report)(
        num_points=report.num_points,
        num_triangles=report.num_triangles,
        num_connected_components=report.num_connected_components,
        boundary_edges=report.boundary_edges,
        non_manifold_edges=np.asarray(((0, 1), (2, 3)), dtype=np.int64),
        inconsistently_oriented_edges=report.boundary_edges,
        degenerate_triangle_ids=report.degenerate_triangle_ids,
        duplicate_triangle_ids=report.duplicate_triangle_ids,
        area_tolerance=report.area_tolerance,
    )
    monkeypatch.setattr(
        "studio.processing.cutting.validate_surface",
        lambda _surface: invalid_report,
    )

    with pytest.raises(
        SurfaceCutError,
        match=r"non-manifold edges=2",
    ):
        cut_surface_with_plane(
            source,
            origin=(0.0, 0.0, 1.0),
            normal=(0.0, 0.0, 1.0),
        )


def test_snaps_near_plane_vertex_instead_of_creating_numerical_sliver() -> None:
    source = surface_from_triangles(
        [
            (3.1e-7, 0.0, 0.0),
            (1.0, 1.0, 0.0),
            (1.0, 0.0, 1.0),
            (-1.0, 1.0, 0.0),
            (-1.0, 0.0, 1.0),
        ],
        [(0, 1, 2), (0, 3, 4)],
    )

    result = cut_surface_with_plane(
        source,
        origin=(0.0, 0.0, 0.0),
        normal=(1.0, 0.0, 0.0),
    )

    assert result.output_num_triangles == 1
    assert result.num_discarded_degenerate_triangles == 0
    assert result.validation.num_degenerate_triangles == 0
    assert result.surface.points()[0, 0] == pytest.approx(0.0, abs=1.0e-15)


def test_keeps_largest_region_when_winding_surface_crosses_plane_repeatedly() -> None:
    source = _winding_tube_surface()
    assert validate_surface(source).is_valid_for_meshing

    result = cut_surface_with_plane(
        source,
        origin=(0.0, 0.0, 0.0),
        normal=(1.0, 0.0, 0.0),
    )
    openings = detect_openings(result.surface)
    capped = cap_openings(result.surface, openings, source=BoundarySource.CUT)

    assert result.num_components_before_filter == 2
    assert result.num_discarded_components == 1
    assert result.num_discarded_triangles > 0
    assert result.validation.num_connected_components == 1
    assert len(openings) == 2
    assert capped.validation.is_valid_for_meshing


def test_finds_connected_plane_cut_candidates() -> None:
    candidates = plane_cut_candidates(
        _winding_tube_surface(),
        origin=(0.0, 0.0, 0.0),
        normal=(1.0, 0.0, 0.0),
    )

    assert len(candidates) == 4
    assert [candidate.candidate_id for candidate in candidates] == [0, 1, 2, 3]
    assert [candidate.centroid[1] for candidate in candidates] == pytest.approx(
        (1.0, 3.0, 5.0, 7.0), abs=0.01
    )
    assert all(candidate.closed for candidate in candidates)
    assert all(candidate.length > 0.0 for candidate in candidates)


def test_cuts_only_the_selected_plane_intersection() -> None:
    source = _winding_tube_surface()
    candidates = plane_cut_candidates(
        source,
        origin=(0.0, 0.0, 0.0),
        normal=(1.0, 0.0, 0.0),
    )

    result = cut_surface_with_plane(
        source,
        origin=(0.0, 0.0, 0.0),
        normal=(1.0, 0.0, 0.0),
        selected_candidate_points=(candidates[0].representative_point,),
    )
    openings = detect_openings(result.surface)

    assert len(openings) == 1
    assert openings[0].centroid == pytest.approx((0.0, 1.0, 0.0), abs=0.01)
    assert result.validation.num_connected_components == 1
    assert result.validation.num_non_manifold_edges == 0
    assert result.validation.num_inconsistently_oriented_edges == 0


def test_rejects_inconsistent_selected_plane_intersections() -> None:
    source = _winding_tube_surface()
    candidates = plane_cut_candidates(
        source,
        origin=(0.0, 0.0, 0.0),
        normal=(1.0, 0.0, 0.0),
    )

    with pytest.raises(SurfaceCutError, match="consistent kept side"):
        cut_surface_with_plane(
            source,
            origin=(0.0, 0.0, 0.0),
            normal=(1.0, 0.0, 0.0),
            selected_candidate_points=(
                candidates[0].representative_point,
                candidates[2].representative_point,
            ),
        )
