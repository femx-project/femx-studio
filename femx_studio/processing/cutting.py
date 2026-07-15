"""Clip triangular surfaces with a plane while preserving boundary labels."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np
from vtk import vtkCellArray, vtkPoints, vtkPolyData
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray

from femx_studio.model import SurfaceModel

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


def _vector3(values: Iterable[float],
             name: str
    ) -> np.ndarray:
    vector = np.asarray(tuple(values), dtype=float)
    if vector.shape != (3,) or not np.all(np.isfinite(vector)):
        raise SurfaceCutError(f"{name} must contain three finite values")
    return vector


def _make_poly_data(points: np.ndarray,
                    triangles: np.ndarray,
                    labels: np.ndarray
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

    def union(first: int,
              second: int
        ) -> None:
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
    return tuple(
        np.asarray(grouped[root], dtype=np.int64) for root in sorted(grouped)
    )


def cut_surface_with_plane(surface: SurfaceModel,
                           origin: Iterable[float],
                           normal: Iterable[float],
                           *,
                           keep_positive: bool = True,
                           keep_largest_component: bool = True
    ) -> PlaneCutResult:
    """Keep one side of a plane and leave the cut section open.

    Existing triangles retain their boundary IDs. Intersections on shared mesh
    edges reuse the same generated point, so the new opening is topologically
    connected and can be passed directly to opening detection and capping. By
    default, disconnected fragments created by repeated plane intersections
    are discarded so the retained surface remains one meshable fluid region.
    """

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
    area_tolerance = (
        validation_scale * validation_scale * np.finfo(float).eps * 100.0
    )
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
        geometric_distances[near_plane, np.newaxis]
        * plane_normal[np.newaxis, :]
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

    def intersection(first: int,
                     second: int
        ) -> int:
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
    issues = [
        f"{name}={count}" for name, count in invalid_counts.items() if count
    ]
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
