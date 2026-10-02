"""Clip triangular surfaces with a plane while preserving boundary labels."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np
from vtk import vtkCellArray, vtkPoints, vtkPolyData
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray

from studio.model import SurfaceModel

from .validation import SurfaceValidationReport, validate_surface


class SurfaceCutError(RuntimeError):
    """Raised when a plane cannot produce a valid clipped surface."""


@dataclass(frozen=True, slots=True)
class PlaneCutResult:
    """Surface and validation information produced by a plane cut."""

    surface: SurfaceModel
    validation: SurfaceValidationReport
    input_num_triangles: int
    output_num_triangles: int
    num_components_before_filter: int
    num_discarded_components: int
    num_discarded_triangles: int
    num_discarded_degenerate_triangles: int


@dataclass(frozen=True, slots=True)
class PlaneCutCandidate:
    """One connected intersection between a surface and a cutting plane."""

    candidate_id: int
    centroid: tuple[float, float, float]
    representative_point: tuple[float, float, float]
    segments: tuple[tuple[tuple[float, float, float], tuple[float, float, float]], ...]
    length: float
    closed: bool


@dataclass(slots=True)
class _SplitPlaneSurface:
    points: np.ndarray
    triangles: np.ndarray
    labels: np.ndarray
    triangle_sides: np.ndarray
    candidates: tuple[PlaneCutCandidate, ...]
    candidate_edges: tuple[frozenset[tuple[int, int]], ...]
    num_discarded_degenerate_triangles: int


def _vector3(values: Iterable[float], name: str) -> np.ndarray:
    vector = np.asarray(tuple(values), dtype=float)
    if vector.shape != (3,) or not np.all(np.isfinite(vector)):
        raise SurfaceCutError(f"{name} must contain three finite values")
    return vector


def _make_poly_data(
    points: np.ndarray, triangles: np.ndarray, labels: np.ndarray
) -> vtkPolyData:
    vtk_points = vtkPoints()
    vtk_points.SetData(numpy_to_vtk(points, deep=True))

    polygons = vtkCellArray()
    offsets = np.arange(0, 3 * (len(triangles) + 1), 3, dtype=np.int64)
    polygons.SetData(
        numpy_to_vtkIdTypeArray(offsets, deep=True),
        numpy_to_vtkIdTypeArray(triangles.reshape(-1), deep=True),
    )

    boundary_ids = numpy_to_vtk(labels.astype(np.int32), deep=True)
    boundary_ids.SetName("boundary_id")

    output = vtkPolyData()
    output.SetPoints(vtk_points)
    output.SetPolys(polygons)
    output.GetCellData().AddArray(boundary_ids)
    output.GetCellData().SetActiveScalars("boundary_id")
    return output


def _triangle_regions(triangles: np.ndarray) -> tuple[np.ndarray, ...]:
    """Group triangles that share points into deterministic connected regions."""

    parents = np.arange(len(triangles), dtype=np.int64)

    def find(cell_id: int) -> int:
        root = cell_id
        while int(parents[root]) != root:
            root = int(parents[root])
        while cell_id != root:
            following = int(parents[cell_id])
            parents[cell_id] = root
            cell_id = following
        return root

    def union(first: int, second: int) -> None:
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parents[max(first_root, second_root)] = min(first_root, second_root)

    point_owner: dict[int, int] = {}
    for cell_id, triangle in enumerate(triangles):
        for point_id in triangle:
            point = int(point_id)
            if point in point_owner:
                union(cell_id, point_owner[point])
            else:
                point_owner[point] = cell_id

    grouped: dict[int, list[int]] = {}
    for cell_id in range(len(triangles)):
        grouped.setdefault(find(cell_id), []).append(cell_id)
    return tuple(np.asarray(grouped[root], dtype=np.int64) for root in sorted(grouped))


def _split_surface_with_plane(
    surface: SurfaceModel,
    origin: Iterable[float],
    normal: Iterable[float],
) -> _SplitPlaneSurface:
    """Split triangles at a plane without yet discarding either side."""

    surface.validate()
    plane_origin = _vector3(origin, "origin")
    plane_normal = _vector3(normal, "normal")
    normal_length = float(np.linalg.norm(plane_normal))
    if normal_length == 0.0:
        raise SurfaceCutError("normal must not be zero")
    plane_normal /= normal_length

    input_points = np.asarray(surface.points(), dtype=np.float64)
    input_triangles = surface.triangles()
    input_labels = surface.boundary_ids()
    validation_scale = max(float(np.ptp(input_points, axis=0).max()), 1.0)
    area_tolerance = validation_scale * validation_scale * np.finfo(float).eps * 100.0
    tolerance = np.sqrt(2.0 * area_tolerance)
    geometric_distances = (input_points - plane_origin) @ plane_normal
    near_plane = np.abs(geometric_distances) <= tolerance
    split_points = input_points.copy()
    split_points[near_plane] -= (
        geometric_distances[near_plane, np.newaxis] * plane_normal[np.newaxis, :]
    )
    signed_distances = geometric_distances.copy()
    signed_distances[near_plane] = 0.0
    if not np.any(signed_distances > tolerance) or not np.any(
        signed_distances < -tolerance
    ):
        raise SurfaceCutError("cut plane does not intersect the surface")

    points = [point.copy() for point in split_points]
    point_distances = [float(value) for value in signed_distances]
    edge_intersections: dict[tuple[int, int], int] = {}
    output_triangles: list[tuple[int, int, int]] = []
    output_labels: list[int] = []
    output_sides: list[int] = []

    def intersection(first: int, second: int) -> int:
        first_distance = float(signed_distances[first])
        second_distance = float(signed_distances[second])
        if abs(first_distance) <= tolerance:
            return first
        if abs(second_distance) <= tolerance:
            return second

        edge = tuple(sorted((first, second)))
        if edge in edge_intersections:
            return edge_intersections[edge]
        fraction = first_distance / (first_distance - second_distance)
        coordinate = split_points[first] + fraction * (
            split_points[second] - split_points[first]
        )
        point_id = len(points)
        points.append(coordinate)
        point_distances.append(0.0)
        edge_intersections[edge] = point_id
        return point_id

    def clipped_polygon(
        polygon: list[int],
        *,
        positive: bool,
    ) -> list[int]:
        clipped: list[int] = []
        for index, first in enumerate(polygon):
            second = polygon[(index + 1) % len(polygon)]
            if positive:
                first_inside = signed_distances[first] >= -tolerance
                second_inside = signed_distances[second] >= -tolerance
            else:
                first_inside = signed_distances[first] <= tolerance
                second_inside = signed_distances[second] <= tolerance
            if first_inside and second_inside:
                clipped.append(second)
            elif first_inside and not second_inside:
                clipped.append(intersection(first, second))
            elif not first_inside and second_inside:
                clipped.append(intersection(first, second))
                clipped.append(second)

        deduplicated: list[int] = []
        for point_id in clipped:
            if not deduplicated or point_id != deduplicated[-1]:
                deduplicated.append(point_id)
        if len(deduplicated) > 1 and deduplicated[0] == deduplicated[-1]:
            deduplicated.pop()
        return deduplicated

    def triangulate(polygon: list[int]) -> tuple[tuple[int, int, int], ...]:
        if len(polygon) < 3:
            return ()
        if len(polygon) > 4:
            raise SurfaceCutError("plane splitting produced an unexpected polygon")
        if len(polygon) == 3:
            return (tuple(polygon),)

        triangulations = (
            (
                (polygon[0], polygon[1], polygon[2]),
                (polygon[0], polygon[2], polygon[3]),
            ),
            (
                (polygon[0], polygon[1], polygon[3]),
                (polygon[1], polygon[2], polygon[3]),
            ),
        )

        def minimum_double_area(
            candidate: tuple[tuple[int, int, int], ...],
        ) -> float:
            return min(
                float(
                    np.linalg.norm(
                        np.cross(
                            points[second] - points[first],
                            points[third] - points[first],
                        )
                    )
                )
                for first, second, third in candidate
            )

        return max(triangulations, key=minimum_double_area)

    for triangle, boundary_id in zip(input_triangles, input_labels, strict=True):
        polygon = [int(point_id) for point_id in triangle]
        distances = signed_distances[triangle]
        has_positive = bool(np.any(distances > tolerance))
        has_negative = bool(np.any(distances < -tolerance))
        if has_positive and has_negative:
            sides = (
                (clipped_polygon(polygon, positive=True), 1),
                (clipped_polygon(polygon, positive=False), -1),
            )
        elif has_positive:
            sides = ((polygon, 1),)
        elif has_negative:
            sides = ((polygon, -1),)
        else:
            sides = ((polygon, 0),)

        for clipped, side in sides:
            triangles = triangulate(clipped)
            output_triangles.extend(triangles)
            output_labels.extend([int(boundary_id)] * len(triangles))
            output_sides.extend([side] * len(triangles))

    triangle_array = np.asarray(output_triangles, dtype=np.int64)
    label_array = np.asarray(output_labels, dtype=np.int64)
    side_array = np.asarray(output_sides, dtype=np.int8)
    point_array = np.asarray(points, dtype=float)
    corners = point_array[triangle_array]
    double_areas = np.linalg.norm(
        np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]),
        axis=1,
    )
    nondegenerate = double_areas > 2.0 * area_tolerance
    num_discarded_degenerate_triangles = int(np.count_nonzero(~nondegenerate))
    triangle_array = triangle_array[nondegenerate]
    label_array = label_array[nondegenerate]
    side_array = side_array[nondegenerate]
    if not len(triangle_array):
        raise SurfaceCutError("cut produced only degenerate triangles")

    edge_cells: dict[tuple[int, int], list[int]] = {}
    for cell_id, triangle in enumerate(triangle_array):
        for index, first in enumerate(triangle):
            second = triangle[(index + 1) % 3]
            edge = tuple(sorted((int(first), int(second))))
            edge_cells.setdefault(edge, []).append(cell_id)

    intersection_edges = {
        edge
        for edge, cell_ids in edge_cells.items()
        if point_distances[edge[0]] == 0.0
        and point_distances[edge[1]] == 0.0
        and 1 in {int(side_array[cell_id]) for cell_id in cell_ids}
        and -1 in {int(side_array[cell_id]) for cell_id in cell_ids}
    }

    point_edges: dict[int, list[tuple[int, int]]] = {}
    for edge in intersection_edges:
        point_edges.setdefault(edge[0], []).append(edge)
        point_edges.setdefault(edge[1], []).append(edge)

    unvisited = set(intersection_edges)
    candidate_records: list[
        tuple[
            tuple[float, float, float],
            tuple[float, float, float],
            tuple[tuple[tuple[float, float, float], tuple[float, float, float]], ...],
            float,
            bool,
            frozenset[tuple[int, int]],
        ]
    ] = []
    while unvisited:
        first_edge = min(unvisited)
        pending = [first_edge]
        component_edges: set[tuple[int, int]] = set()
        component_points: set[int] = set()
        while pending:
            edge = pending.pop()
            if edge not in unvisited:
                continue
            unvisited.remove(edge)
            component_edges.add(edge)
            component_points.update(edge)
            for point_id in edge:
                pending.extend(point_edges[point_id])

        ordered_edges = tuple(sorted(component_edges))
        coordinates = point_array[np.asarray(sorted(component_points), dtype=np.int64)]
        centroid = tuple(float(value) for value in coordinates.mean(axis=0))
        segments = tuple(
            (
                tuple(float(value) for value in point_array[edge[0]]),
                tuple(float(value) for value in point_array[edge[1]]),
            )
            for edge in ordered_edges
        )
        first_segment = segments[0]
        representative = tuple(
            (first_segment[0][axis] + first_segment[1][axis]) * 0.5 for axis in range(3)
        )
        length = sum(
            float(np.linalg.norm(point_array[second] - point_array[first]))
            for first, second in ordered_edges
        )
        degrees = {
            point_id: sum(point_id in edge for edge in component_edges)
            for point_id in component_points
        }
        candidate_records.append(
            (
                centroid,
                representative,
                segments,
                length,
                all(degree == 2 for degree in degrees.values()),
                frozenset(component_edges),
            )
        )

    candidate_records.sort(key=lambda record: (record[0], record[1]))
    candidates = tuple(
        PlaneCutCandidate(
            candidate_id=index,
            centroid=record[0],
            representative_point=record[1],
            segments=record[2],
            length=record[3],
            closed=record[4],
        )
        for index, record in enumerate(candidate_records)
    )
    candidate_edges = tuple(record[5] for record in candidate_records)
    return _SplitPlaneSurface(
        points=point_array,
        triangles=triangle_array,
        labels=label_array,
        triangle_sides=side_array,
        candidates=candidates,
        candidate_edges=candidate_edges,
        num_discarded_degenerate_triangles=num_discarded_degenerate_triangles,
    )


def plane_cut_candidates(
    surface: SurfaceModel,
    origin: Iterable[float],
    normal: Iterable[float],
) -> tuple[PlaneCutCandidate, ...]:
    """Return connected surface/plane intersections available for selection."""

    return _split_surface_with_plane(surface, origin, normal).candidates


def _point_segment_distance_squared(
    point: np.ndarray,
    first: np.ndarray,
    second: np.ndarray,
) -> float:
    direction = second - first
    squared_length = float(direction @ direction)
    if squared_length == 0.0:
        delta = point - first
        return float(delta @ delta)
    fraction = float((point - first) @ direction) / squared_length
    fraction = min(max(fraction, 0.0), 1.0)
    delta = point - (first + fraction * direction)
    return float(delta @ delta)


def _selected_candidate_ids(
    split: _SplitPlaneSurface,
    selected_candidate_points: Iterable[Iterable[float]],
) -> set[int]:
    selectors = tuple(
        _vector3(values, "selected candidate point")
        for values in selected_candidate_points
    )
    if not selectors:
        raise SurfaceCutError("select at least one cut intersection")
    if not split.candidates:
        raise SurfaceCutError("cut plane does not contain selectable intersections")

    selected: set[int] = set()
    for selector in selectors:
        candidate = min(
            split.candidates,
            key=lambda item: min(
                _point_segment_distance_squared(
                    selector,
                    np.asarray(segment[0]),
                    np.asarray(segment[1]),
                )
                for segment in item.segments
            ),
        )
        selected.add(candidate.candidate_id)
    return selected


def _cut_surface_with_selected_candidates(
    surface: SurfaceModel,
    origin: Iterable[float],
    normal: Iterable[float],
    selected_candidate_points: Iterable[Iterable[float]],
    *,
    keep_positive: bool,
    keep_largest_component: bool,
) -> PlaneCutResult:
    split = _split_surface_with_plane(surface, origin, normal)
    selected_ids = _selected_candidate_ids(split, selected_candidate_points)
    blocked_edges = frozenset(
        edge
        for candidate_id in selected_ids
        for edge in split.candidate_edges[candidate_id]
    )

    parents = np.arange(len(split.triangles), dtype=np.int64)

    def find(cell_id: int) -> int:
        root = cell_id
        while int(parents[root]) != root:
            root = int(parents[root])
        while cell_id != root:
            following = int(parents[cell_id])
            parents[cell_id] = root
            cell_id = following
        return root

    def union(first: int, second: int) -> None:
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parents[max(first_root, second_root)] = min(first_root, second_root)

    edge_cells: dict[tuple[int, int], list[int]] = {}
    for cell_id, triangle in enumerate(split.triangles):
        for index, first in enumerate(triangle):
            second = triangle[(index + 1) % 3]
            edge = tuple(sorted((int(first), int(second))))
            edge_cells.setdefault(edge, []).append(cell_id)
    for edge, cell_ids in edge_cells.items():
        if edge in blocked_edges:
            continue
        for cell_id in cell_ids[1:]:
            union(cell_ids[0], cell_id)

    keep_side = 1 if keep_positive else -1
    discard_side = -keep_side
    kept_roots: set[int] = set()
    discarded_roots: set[int] = set()
    for edge in blocked_edges:
        for cell_id in edge_cells.get(edge, ()):
            side = int(split.triangle_sides[cell_id])
            if side == keep_side:
                kept_roots.add(find(cell_id))
            elif side == discard_side:
                discarded_roots.add(find(cell_id))

    conflicts = kept_roots & discarded_roots
    if conflicts:
        raise SurfaceCutError(
            "selected cut intersections do not define a consistent kept side; "
            "select the intervening intersections or switch the kept side"
        )
    if not discarded_roots:
        raise SurfaceCutError(
            "selected cut intersections do not bound a removable side"
        )

    retained_ids = np.asarray(
        [
            cell_id
            for cell_id in range(len(split.triangles))
            if find(cell_id) not in discarded_roots
        ],
        dtype=np.int64,
    )
    if not len(retained_ids):
        raise SurfaceCutError("cut removed the entire surface")
    triangles = split.triangles[retained_ids]
    labels = split.labels[retained_ids]

    regions = _triangle_regions(triangles)
    num_components_before_filter = len(regions)
    num_discarded_triangles = 0
    if keep_largest_component and len(regions) > 1:
        largest_region = max(
            regions,
            key=lambda cell_ids: (len(cell_ids), -int(cell_ids[0])),
        )
        num_discarded_triangles = len(triangles) - len(largest_region)
        triangles = triangles[largest_region]
        labels = labels[largest_region]

    used_point_ids = np.unique(triangles)
    old_to_new = np.full(len(split.points), -1, dtype=np.int64)
    old_to_new[used_point_ids] = np.arange(len(used_point_ids), dtype=np.int64)
    compact_triangles = old_to_new[triangles]
    compact_points = split.points[used_point_ids]
    used_boundary_ids = {int(value) for value in np.unique(labels)}
    boundaries = {
        boundary_id: boundary
        for boundary_id, boundary in surface.boundaries.items()
        if boundary_id in used_boundary_ids
    }
    clipped_surface = SurfaceModel(
        poly_data=_make_poly_data(compact_points, compact_triangles, labels),
        boundaries=boundaries,
        length_unit=surface.length_unit,
    )
    report = validate_surface(clipped_surface)
    invalid_counts = {
        "non-manifold edges": report.num_non_manifold_edges,
        "orientation issues": report.num_inconsistently_oriented_edges,
        "degenerate triangles": report.num_degenerate_triangles,
        "duplicate triangles": report.num_duplicate_triangles,
    }
    issues = [f"{name}={count}" for name, count in invalid_counts.items() if count]
    if issues:
        raise SurfaceCutError(
            "selected plane clipping produced invalid surface topology: "
            + ", ".join(issues)
        )

    return PlaneCutResult(
        surface=clipped_surface,
        validation=report,
        input_num_triangles=surface.num_triangles,
        output_num_triangles=clipped_surface.num_triangles,
        num_components_before_filter=num_components_before_filter,
        num_discarded_components=(
            num_components_before_filter - 1 if keep_largest_component else 0
        ),
        num_discarded_triangles=num_discarded_triangles,
        num_discarded_degenerate_triangles=(split.num_discarded_degenerate_triangles),
    )


def cut_surface_with_plane(
    surface: SurfaceModel,
    origin: Iterable[float],
    normal: Iterable[float],
    *,
    keep_positive: bool = True,
    keep_largest_component: bool = True,
    selected_candidate_points: Iterable[Iterable[float]] | None = None,
) -> PlaneCutResult:
    """Keep one side of a plane and leave the cut section open.

    Existing triangles retain their boundary IDs. Intersections on shared mesh
    edges reuse the same generated point, so the new opening is topologically
    connected and can be passed directly to opening detection and capping. If
    ``selected_candidate_points`` is supplied, only the nearest connected
    intersections are opened; unselected intersections remain joined. By
    default, disconnected fragments are discarded so the retained surface
    remains one meshable fluid region.
    """

    if selected_candidate_points is not None:
        return _cut_surface_with_selected_candidates(
            surface,
            origin,
            normal,
            selected_candidate_points,
            keep_positive=keep_positive,
            keep_largest_component=keep_largest_component,
        )

    surface.validate()
    plane_origin = _vector3(origin, "origin")
    plane_normal = _vector3(normal, "normal")
    normal_length = float(np.linalg.norm(plane_normal))
    if normal_length == 0.0:
        raise SurfaceCutError("normal must not be zero")
    plane_normal /= normal_length

    # VTK readers commonly retain PLY/STL coordinates as float32. Promote
    # before interpolation so cut points remain on the requested plane even
    # when an edge is nearly parallel to it.
    input_points = np.asarray(surface.points(), dtype=np.float64)
    input_triangles = surface.triangles()
    input_labels = surface.boundary_ids()
    validation_scale = max(float(np.ptp(input_points, axis=0).max()), 1.0)
    area_tolerance = validation_scale * validation_scale * np.finfo(float).eps * 100.0
    # Match the length scale implied by validation's area tolerance. Without
    # this, a plane passing extremely close to an existing vertex can create a
    # numerically degenerate sliver. Project near-plane vertices onto the plane
    # instead of deleting those slivers afterward, which would leave a folded
    # or non-planar opening boundary.
    tolerance = np.sqrt(2.0 * area_tolerance)
    geometric_distances = (input_points - plane_origin) @ plane_normal
    near_plane = np.abs(geometric_distances) <= tolerance
    clipping_points = input_points.copy()
    clipping_points[near_plane] -= (
        geometric_distances[near_plane, np.newaxis] * plane_normal[np.newaxis, :]
    )
    signed_distances = geometric_distances.copy()
    signed_distances[near_plane] = 0.0
    if not keep_positive:
        signed_distances *= -1.0

    if not np.any(signed_distances > tolerance) or not np.any(
        signed_distances < -tolerance
    ):
        raise SurfaceCutError("cut plane does not intersect the surface")

    points = [point.copy() for point in clipping_points]
    edge_intersections: dict[tuple[int, int], int] = {}
    output_triangles: list[tuple[int, int, int]] = []
    output_labels: list[int] = []

    def intersection(first: int, second: int) -> int:
        first_distance = float(signed_distances[first])
        second_distance = float(signed_distances[second])
        if abs(first_distance) <= tolerance:
            return first
        if abs(second_distance) <= tolerance:
            return second

        edge = tuple(sorted((first, second)))
        if edge in edge_intersections:
            return edge_intersections[edge]
        fraction = first_distance / (first_distance - second_distance)
        coordinate = clipping_points[first] + fraction * (
            clipping_points[second] - clipping_points[first]
        )
        point_id = len(points)
        points.append(coordinate)
        edge_intersections[edge] = point_id
        return point_id

    for triangle, boundary_id in zip(input_triangles, input_labels, strict=True):
        polygon = [int(point_id) for point_id in triangle]
        clipped: list[int] = []
        for index, first in enumerate(polygon):
            second = polygon[(index + 1) % len(polygon)]
            first_inside = signed_distances[first] >= -tolerance
            second_inside = signed_distances[second] >= -tolerance
            if first_inside and second_inside:
                clipped.append(second)
            elif first_inside and not second_inside:
                clipped.append(intersection(first, second))
            elif not first_inside and second_inside:
                clipped.append(intersection(first, second))
                clipped.append(second)

        deduplicated: list[int] = []
        for point_id in clipped:
            if not deduplicated or point_id != deduplicated[-1]:
                deduplicated.append(point_id)
        if len(deduplicated) > 1 and deduplicated[0] == deduplicated[-1]:
            deduplicated.pop()
        if len(deduplicated) < 3:
            continue
        if len(deduplicated) > 4:
            raise SurfaceCutError("plane clipping produced an unexpected polygon")

        if len(deduplicated) == 4:
            triangulations = (
                (
                    (deduplicated[0], deduplicated[1], deduplicated[2]),
                    (deduplicated[0], deduplicated[2], deduplicated[3]),
                ),
                (
                    (deduplicated[0], deduplicated[1], deduplicated[3]),
                    (deduplicated[1], deduplicated[2], deduplicated[3]),
                ),
            )
        else:
            triangulations = ((tuple(deduplicated),),)

        def minimum_double_area(candidate: tuple[tuple[int, int, int], ...]) -> float:
            return min(
                float(
                    np.linalg.norm(
                        np.cross(
                            points[second] - points[first],
                            points[third] - points[first],
                        )
                    )
                )
                for first, second, third in candidate
            )

        selected = max(triangulations, key=minimum_double_area)
        output_triangles.extend(selected)
        output_labels.extend([int(boundary_id)] * len(selected))

    if not output_triangles:
        raise SurfaceCutError("cut removed the entire surface")

    triangle_array = np.asarray(output_triangles, dtype=np.int64)
    label_array = np.asarray(output_labels, dtype=np.int64)
    point_array = np.asarray(points, dtype=float)
    corners = point_array[triangle_array]
    double_areas = np.linalg.norm(
        np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]),
        axis=1,
    )
    nondegenerate = double_areas > 2.0 * area_tolerance
    num_discarded_degenerate_triangles = int(np.count_nonzero(~nondegenerate))
    triangle_array = triangle_array[nondegenerate]
    label_array = label_array[nondegenerate]
    if not len(triangle_array):
        raise SurfaceCutError("cut produced only degenerate triangles")

    regions = _triangle_regions(triangle_array)
    num_components_before_filter = len(regions)
    num_discarded_triangles = 0
    if keep_largest_component and len(regions) > 1:
        largest_region = max(
            regions,
            key=lambda cell_ids: (len(cell_ids), -int(cell_ids[0])),
        )
        num_discarded_triangles = len(triangle_array) - len(largest_region)
        triangle_array = triangle_array[largest_region]
        label_array = label_array[largest_region]

    used_point_ids = np.unique(triangle_array)
    old_to_new = np.full(len(points), -1, dtype=np.int64)
    old_to_new[used_point_ids] = np.arange(len(used_point_ids), dtype=np.int64)
    compact_triangles = old_to_new[triangle_array]
    compact_points = point_array[used_point_ids]
    used_boundary_ids = {int(value) for value in np.unique(label_array)}
    boundaries = {
        boundary_id: boundary
        for boundary_id, boundary in surface.boundaries.items()
        if boundary_id in used_boundary_ids
    }
    clipped_surface = SurfaceModel(
        poly_data=_make_poly_data(compact_points, compact_triangles, label_array),
        boundaries=boundaries,
        length_unit=surface.length_unit,
    )
    report = validate_surface(clipped_surface)
    invalid_counts = {
        "non-manifold edges": report.num_non_manifold_edges,
        "orientation issues": report.num_inconsistently_oriented_edges,
        "degenerate triangles": report.num_degenerate_triangles,
        "duplicate triangles": report.num_duplicate_triangles,
    }
    issues = [f"{name}={count}" for name, count in invalid_counts.items() if count]
    if issues:
        raise SurfaceCutError(
            "plane clipping produced invalid surface topology: " + ", ".join(issues)
        )

    return PlaneCutResult(
        surface=clipped_surface,
        validation=report,
        input_num_triangles=surface.num_triangles,
        output_num_triangles=clipped_surface.num_triangles,
        num_components_before_filter=num_components_before_filter,
        num_discarded_components=(
            num_components_before_filter - 1 if keep_largest_component else 0
        ),
        num_discarded_triangles=num_discarded_triangles,
        num_discarded_degenerate_triangles=num_discarded_degenerate_triangles,
    )
