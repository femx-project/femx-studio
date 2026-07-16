"""Triangulate opening loops and attach labeled caps to a surface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import gmsh
import numpy as np
from vtk import vtkCellArray, vtkPoints, vtkPolyData
from vtk.util.numpy_support import (
    numpy_to_vtk,
    numpy_to_vtkIdTypeArray,
)

from studio.model import Boundary, BoundarySource, BoundaryType, SurfaceModel

from .openings import OpeningLoop, detect_openings
from .validation import SurfaceValidationReport, build_edge_topology, validate_surface


class CapGenerationError(RuntimeError):
    """Raised when opening loops cannot be converted into valid caps."""


@dataclass(frozen=True, slots=True)
class CapResult:
    """A capped surface and the boundaries introduced by the operation."""

    surface: SurfaceModel
    created_boundary_ids: tuple[int, ...]
    cap_triangle_counts: dict[int, int]
    validation: SurfaceValidationReport


@dataclass(frozen=True, slots=True)
class _CapMesh:
    """One opening mesh with point IDs already mapped to the output surface."""

    interior_points: np.ndarray
    triangles: np.ndarray


_CAP_COLORS = (
    (0.90, 0.55, 0.55),
    (0.50, 0.68, 0.91),
    (0.40, 0.61, 0.55),
    (0.66, 0.55, 0.38),
    (0.55, 0.44, 0.67),
)


def _loop_edges(point_ids: tuple[int, ...]) -> set[tuple[int, int]]:
    return {
        tuple(sorted((point_id, point_ids[(index + 1) % len(point_ids)])))
        for index, point_id in enumerate(point_ids)
    }


def _validate_opening_selection(surface: SurfaceModel,
                                openings: tuple[OpeningLoop, ...]
    ) -> tuple[set[tuple[int, int]], int]:
    topology = build_edge_topology(surface)
    available = {tuple(int(value) for value in edge) for edge in topology.boundary_edges}
    selected: set[tuple[int, int]] = set()

    for opening in openings:
        if len(opening.point_ids) < 3 or len(set(opening.point_ids)) != len(
            opening.point_ids
        ):
            raise CapGenerationError("opening loop must contain at least three unique points")
        if any(point_id < 0 or point_id >= surface.num_points for point_id in opening.point_ids):
            raise CapGenerationError("opening loop references an invalid surface point")

        edges = _loop_edges(opening.point_ids)
        if len(edges) != opening.num_edges:
            raise CapGenerationError("opening loop contains repeated edges")
        missing = edges - available
        if missing:
            raise CapGenerationError(
                f"opening loop contains non-boundary edges: {sorted(missing)}"
            )
        overlap = selected & edges
        if overlap:
            raise CapGenerationError(
                f"opening loops overlap on boundary edges: {sorted(overlap)}"
            )
        selected |= edges

    return selected, len(available)


def _triangulate_loop(surface: SurfaceModel,
                      opening: OpeningLoop
    ) -> np.ndarray:
    point_ids = np.asarray(opening.point_ids, dtype=np.int64)
    coordinates = surface.points()[point_ids]
    normal = np.asarray(opening.plane_normal, dtype=float)
    reference = np.zeros(3)
    reference[int(np.argmin(np.abs(normal)))] = 1.0
    first_axis = np.cross(normal, reference)
    first_axis /= np.linalg.norm(first_axis)
    second_axis = np.cross(normal, first_axis)
    projected = np.column_stack((coordinates @ first_axis, coordinates @ second_axis))

    def cross2d(first: np.ndarray,
                second: np.ndarray
        ) -> float:
        return float(first[0] * second[1] - first[1] * second[0])

    following = np.roll(projected, -1, axis=0)
    signed_double_area = sum(
        cross2d(first, second) for first, second in zip(projected, following, strict=True)
    )
    if signed_double_area == 0.0:
        raise CapGenerationError("opening loop has zero projected area")
    orientation = 1.0 if signed_double_area > 0.0 else -1.0
    scale = max(float(np.ptp(projected, axis=0).max()), 1.0)
    area_tolerance = scale * scale * np.finfo(float).eps * 100.0

    def ear_candidates(
        remaining: tuple[int, ...],
    ) -> Iterable[tuple[int, tuple[int, int, int]]]:
        candidates: list[tuple[float, int, tuple[int, int, int]]] = []
        for position, current in enumerate(remaining):
            previous = remaining[position - 1]
            following_index = remaining[(position + 1) % len(remaining)]
            first = projected[previous]
            second = projected[current]
            third = projected[following_index]
            double_area = orientation * cross2d(second - first, third - first)
            if double_area <= 2.0 * area_tolerance:
                continue
            candidates.append(
                (
                    double_area,
                    position,
                    (
                        previous,
                        current,
                        following_index,
                    ),
                )
            )

        remaining_array = np.asarray(remaining, dtype=np.int64)
        for candidate in sorted(candidates, key=lambda item: (-item[0], item[1])):
            _, position, triangle = candidate
            previous = remaining[position - 1]
            current = remaining[position]
            following_index = remaining[(position + 1) % len(remaining)]
            other_mask = ~np.isin(
                remaining_array,
                (previous, current, following_index),
            )
            other_points = projected[remaining_array[other_mask]]
            first = projected[previous]
            second = projected[current]
            third = projected[following_index]
            if len(other_points):
                side_a = orientation * (
                    (second[0] - first[0]) * (other_points[:, 1] - first[1])
                    - (second[1] - first[1]) * (other_points[:, 0] - first[0])
                )
                side_b = orientation * (
                    (third[0] - second[0]) * (other_points[:, 1] - second[1])
                    - (third[1] - second[1]) * (other_points[:, 0] - second[0])
                )
                side_c = orientation * (
                    (first[0] - third[0]) * (other_points[:, 1] - third[1])
                    - (first[1] - third[1]) * (other_points[:, 0] - third[0])
                )
                contains_vertex = np.any(
                    np.minimum(np.minimum(side_a, side_b), side_c)
                    >= -2.0 * area_tolerance
                )
                if contains_vertex:
                    continue
            yield position, triangle

    remaining = list(range(opening.num_edges))
    triangles: list[tuple[int, int, int]] = []
    # Keep the fast greedy path for the large outer portion of the polygon.
    # For the final vertices, allow ear choices to be revisited: always taking
    # the largest available ear can strand a nearly collinear final triangle
    # even though another valid triangulation exists.
    tail_size = 24
    while len(remaining) > tail_size:
        selected = next(ear_candidates(tuple(remaining)), None)

        if selected is None:
            raise CapGenerationError(
                "opening loop cannot be triangulated without degenerate triangles"
            )
        position, local_triangle = selected
        triangles.append(
            tuple(int(point_ids[index]) for index in local_triangle)
        )
        del remaining[position]

    failed_states: set[tuple[int, ...]] = set()

    def triangulate_tail(state: tuple[int, ...]) -> tuple[tuple[int, int, int], ...] | None:
        if state in failed_states:
            return None
        if len(state) == 3:
            final_coordinates = coordinates[np.asarray(state, dtype=np.int64)]
            final_double_area = np.linalg.norm(
                np.cross(
                    final_coordinates[1] - final_coordinates[0],
                    final_coordinates[2] - final_coordinates[0],
                )
            )
            if final_double_area <= 2.0 * area_tolerance:
                failed_states.add(state)
                return None
            return (
                tuple(int(point_ids[index]) for index in state),
            )

        for position, local_triangle in ear_candidates(state):
            following = state[:position] + state[position + 1 :]
            following_triangles = triangulate_tail(following)
            if following_triangles is not None:
                triangle = tuple(
                    int(point_ids[index]) for index in local_triangle
                )
                return (triangle, *following_triangles)

        failed_states.add(state)
        return None

    tail = triangulate_tail(tuple(remaining))
    if tail is None:
        raise CapGenerationError(
            "opening loop cannot be triangulated without degenerate triangles"
        )
    triangles.extend(tail)

    result = np.asarray(triangles, dtype=np.int64)
    if len(result) != opening.num_edges - 2:
        raise CapGenerationError(
            "cap triangulation did not produce the expected simple-loop topology"
        )
    return result


def _opening_frame(surface: SurfaceModel,
                   opening: OpeningLoop
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    coordinates = surface.points()[np.asarray(opening.point_ids, dtype=np.int64)]
    center = coordinates.mean(axis=0)
    normal = np.asarray(opening.plane_normal, dtype=float)
    reference = np.zeros(3)
    reference[int(np.argmin(np.abs(normal)))] = 1.0
    first_axis = np.cross(normal, reference)
    first_axis /= np.linalg.norm(first_axis)
    second_axis = np.cross(normal, first_axis)
    projected = np.column_stack(
        (
            (coordinates - center) @ first_axis,
            (coordinates - center) @ second_axis,
        )
    )
    return center, first_axis, second_axis, projected


def _cap_target_size(surface: SurfaceModel,
                     opening: OpeningLoop,
                     requested_size: float | None
    ) -> float:
    if requested_size is not None:
        if not np.isfinite(requested_size) or requested_size <= 0.0:
            raise CapGenerationError("cap target size must be positive and finite")
        return float(requested_size)

    points = surface.points()
    opening_point_mask = np.zeros(surface.num_points, dtype=bool)
    opening_point_mask[np.asarray(opening.point_ids, dtype=np.int64)] = True
    surface_triangles = surface.triangles()
    adjacent_mask = np.any(opening_point_mask[surface_triangles], axis=1)
    adjacent_triangles = surface_triangles[adjacent_mask]

    # A plane cut can leave a narrow row of clipped wall triangles directly at
    # the rim. Their small areas do not represent the original surface mesh
    # size. Prefer the first topological ring beyond them; for an existing
    # opening with no further ring, fall back to the adjacent triangles.
    adjacent_point_mask = np.zeros(surface.num_points, dtype=bool)
    adjacent_point_mask[np.unique(adjacent_triangles)] = True
    nearby_mask = ~adjacent_mask & np.any(
        adjacent_point_mask[surface_triangles],
        axis=1,
    )
    reference_triangles = surface_triangles[nearby_mask]
    if not len(reference_triangles):
        reference_triangles = adjacent_triangles

    corners = points[reference_triangles]
    double_areas = np.linalg.norm(
        np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]),
        axis=1,
    )
    # Convert each nearby wall-triangle area to the edge length of an
    # equilateral triangle with the same area, then use a robust local median.
    equivalent_edge_lengths = np.sqrt(2.0 * double_areas / np.sqrt(3.0))
    target_size = float(np.median(equivalent_edge_lengths))
    if not np.isfinite(target_size) or target_size <= 0.0:
        raise CapGenerationError("opening boundary has an invalid edge length")
    return target_size


def _repair_degenerate_cap_triangles(surface: SurfaceModel,
                                     opening: OpeningLoop,
                                     interior_points: np.ndarray,
                                     triangles: np.ndarray,
                                     first_interior_point_id: int
    ) -> np.ndarray:
    """Flip local diagonals when Gmsh leaves a nearly collinear rim ear."""

    surface_points = surface.points()
    scale = max(float(np.ptp(surface_points, axis=0).max()), 1.0)
    minimum_double_area = (
        2.0 * scale * scale * np.finfo(float).eps * 100.0
    )
    coordinates = np.empty(
        (first_interior_point_id + len(interior_points), 3),
        dtype=float,
    )
    coordinates[: surface.num_points] = surface_points
    coordinates[first_interior_point_id:] = interior_points
    repaired = triangles.copy()
    normal = np.asarray(opening.plane_normal, dtype=float)

    def signed_double_areas(candidate: np.ndarray) -> np.ndarray:
        corners = coordinates[candidate]
        return np.asarray(
            np.cross(
                corners[:, 1] - corners[:, 0],
                corners[:, 2] - corners[:, 0],
            )
            @ normal,
            dtype=float,
        )

    while True:
        signed_areas = signed_double_areas(repaired)
        degenerate_ids = np.flatnonzero(
            np.abs(signed_areas) <= minimum_double_area
        )
        if not len(degenerate_ids):
            return repaired
        nondegenerate_signs = np.sign(
            signed_areas[np.abs(signed_areas) > minimum_double_area]
        )
        mesh_sign = float(np.sign(np.sum(nondegenerate_signs)))
        if mesh_sign == 0.0:
            raise CapGenerationError(
                "cap meshing produced no consistently oriented valid triangles"
            )

        edge_triangles: dict[tuple[int, int], list[int]] = {}
        for triangle_id, triangle in enumerate(repaired):
            for edge_index in range(3):
                edge = tuple(
                    sorted(
                        (
                            int(triangle[edge_index]),
                            int(triangle[(edge_index + 1) % 3]),
                        )
                    )
                )
                edge_triangles.setdefault(edge, []).append(triangle_id)

        repaired_one = False
        for triangle_id in degenerate_ids:
            triangle = repaired[triangle_id]
            candidates: list[
                tuple[float, int, np.ndarray, np.ndarray]
            ] = []
            for edge_index in range(3):
                first = int(triangle[edge_index])
                second = int(triangle[(edge_index + 1) % 3])
                ear = int(triangle[(edge_index + 2) % 3])
                edge = tuple(sorted((first, second)))
                incident = edge_triangles[edge]
                if len(incident) != 2:
                    continue
                neighbor_id = (
                    incident[0] if incident[1] == triangle_id else incident[1]
                )
                neighbor = repaired[neighbor_id]
                opposite = next(
                    (
                        int(point_id)
                        for point_id in neighbor
                        if point_id not in (first, second)
                    ),
                    None,
                )
                if opposite is None or opposite == ear:
                    continue
                new_edge = tuple(sorted((ear, opposite)))
                if new_edge in edge_triangles:
                    continue

                replacement = np.asarray(
                    (
                        (ear, first, opposite),
                        (ear, opposite, second),
                    ),
                    dtype=np.int64,
                )
                replacement_areas = signed_double_areas(replacement)
                if np.any(
                    replacement_areas * mesh_sign <= minimum_double_area
                ):
                    continue
                candidates.append(
                    (
                        float(np.min(np.abs(replacement_areas))),
                        neighbor_id,
                        replacement[0],
                        replacement[1],
                    )
                )

            if candidates:
                _, neighbor_id, first_replacement, second_replacement = max(
                    candidates,
                    key=lambda candidate: candidate[0],
                )
                repaired[triangle_id] = first_replacement
                repaired[neighbor_id] = second_replacement
                repaired_one = True
                break

        if not repaired_one:
            raise CapGenerationError(
                "cap meshing produced degenerate triangles that could not be repaired"
            )


def _remesh_opening(surface: SurfaceModel,
                    opening: OpeningLoop,
                    first_interior_point_id: int,
                    target_size: float | None
    ) -> _CapMesh:
    """Fill one fixed rim with a target-sized planar triangle mesh."""

    if gmsh.isInitialized():
        raise CapGenerationError(
            "Gmsh is already initialized; cap meshing must own its process state"
        )

    center, first_axis, second_axis, projected = _opening_frame(surface, opening)
    mesh_size = _cap_target_size(surface, opening, target_size)
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.ElementOrder", 1)
        gmsh.option.setNumber("Mesh.MeshSizeMin", mesh_size)
        gmsh.option.setNumber("Mesh.MeshSizeMax", mesh_size)
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
        gmsh.model.add("femx-studio-cap")

        point_entities = [
            gmsh.model.geo.addPoint(float(x), float(y), 0.0, mesh_size)
            for x, y in projected
        ]
        line_entities = [
            gmsh.model.geo.addLine(
                point_entities[index],
                point_entities[(index + 1) % opening.num_edges],
            )
            for index in range(opening.num_edges)
        ]
        curve_loop = gmsh.model.geo.addCurveLoop(line_entities)
        plane_surface = gmsh.model.geo.addPlaneSurface([curve_loop])
        gmsh.model.geo.synchronize()
        for line_entity in line_entities:
            gmsh.model.mesh.setTransfiniteCurve(line_entity, 2)
        gmsh.model.mesh.generate(2)

        node_tags, node_coordinates, _ = gmsh.model.mesh.getNodes()
        coordinates_by_tag = {
            int(tag): coordinate
            for tag, coordinate in zip(
                node_tags,
                np.asarray(node_coordinates, dtype=float).reshape((-1, 3)),
                strict=True,
            )
        }
        output_id_by_node_tag: dict[int, int] = {}
        for point_entity, point_id in zip(
            point_entities,
            opening.point_ids,
            strict=True,
        ):
            point_node_tags, _, _ = gmsh.model.mesh.getNodes(0, point_entity)
            if len(point_node_tags) != 1:
                raise CapGenerationError(
                    "cap meshing changed an opening boundary vertex"
                )
            output_id_by_node_tag[int(point_node_tags[0])] = int(point_id)

        if any(
            len(gmsh.model.mesh.getNodes(1, line_entity)[0])
            for line_entity in line_entities
        ):
            raise CapGenerationError("cap meshing subdivided an opening boundary edge")

        element_types, _element_tags, element_nodes = gmsh.model.mesh.getElements(
            2,
            plane_surface,
        )
        triangle_node_tags: list[np.ndarray] = []
        for element_type, connectivity in zip(
            element_types,
            element_nodes,
            strict=True,
        ):
            name, dimension, order, num_nodes, _, _ = (
                gmsh.model.mesh.getElementProperties(int(element_type))
            )
            if dimension != 2 or order != 1 or num_nodes != 3:
                raise CapGenerationError(
                    f"unsupported cap element: {name} (order {order})"
                )
            triangle_node_tags.append(
                np.asarray(connectivity, dtype=np.int64).reshape((-1, 3))
            )
        if not triangle_node_tags:
            raise CapGenerationError("Gmsh generated no cap triangles")
        gmsh_triangles = np.vstack(triangle_node_tags)

        used_node_tags = {int(value) for value in gmsh_triangles.reshape(-1)}
        interior_node_tags = sorted(used_node_tags - output_id_by_node_tag.keys())
        interior_points = np.empty((len(interior_node_tags), 3), dtype=float)
        for offset, node_tag in enumerate(interior_node_tags):
            try:
                planar_coordinate = coordinates_by_tag[node_tag]
            except KeyError as error:
                raise CapGenerationError(
                    "cap triangle references an unknown Gmsh node"
                ) from error
            interior_points[offset] = (
                center
                + planar_coordinate[0] * first_axis
                + planar_coordinate[1] * second_axis
            )
            output_id_by_node_tag[node_tag] = first_interior_point_id + offset

        triangles = np.asarray(
            [
                [output_id_by_node_tag[int(node_tag)] for node_tag in triangle]
                for triangle in gmsh_triangles
            ],
            dtype=np.int64,
        )
        triangles = _repair_degenerate_cap_triangles(
            surface,
            opening,
            interior_points,
            triangles,
            first_interior_point_id,
        )
        return _CapMesh(interior_points=interior_points, triangles=triangles)
    except CapGenerationError:
        raise
    except Exception as error:
        raise CapGenerationError(f"Gmsh cap meshing failed: {error}") from error
    finally:
        gmsh.finalize()


def _orient_cap(triangles: np.ndarray,
                opening: OpeningLoop,
                directed_surface_edges: dict[tuple[int, int], tuple[int, int]]
    ) -> np.ndarray:
    directed_cap_edges = np.concatenate(
        (
            triangles[:, [0, 1]],
            triangles[:, [1, 2]],
            triangles[:, [2, 0]],
        ),
        axis=0,
    )
    same = 0
    opposite = 0
    for first, second in directed_cap_edges:
        edge = tuple(sorted((int(first), int(second))))
        surface_direction = directed_surface_edges.get(edge)
        if surface_direction is None:
            continue
        if surface_direction == (int(first), int(second)):
            same += 1
        else:
            opposite += 1

    if same + opposite != opening.num_edges or (same and opposite):
        raise CapGenerationError(
            "cap boundary orientation is inconsistent with the source surface"
        )
    if same:
        oriented = triangles.copy()
        oriented[:, [1, 2]] = oriented[:, [2, 1]]
        return oriented
    return triangles


def _make_poly_data(source: SurfaceModel,
                    point_coordinates: np.ndarray,
                    triangles: np.ndarray,
                    boundary_ids: np.ndarray
    ) -> vtkPolyData:
    points = vtkPoints()
    points.SetData(numpy_to_vtk(point_coordinates, deep=True))

    polygons = vtkCellArray()
    offsets = np.arange(0, 3 * (len(triangles) + 1), 3, dtype=np.int64)
    polygons.SetData(
        numpy_to_vtkIdTypeArray(offsets, deep=True),
        numpy_to_vtkIdTypeArray(triangles.reshape(-1), deep=True),
    )

    labels = numpy_to_vtk(boundary_ids.astype(np.int32), deep=True)
    labels.SetName("boundary_id")

    output = vtkPolyData()
    output.SetPoints(points)
    output.SetPolys(polygons)
    source_point_data = source.poly_data.GetPointData()
    if source_point_data.GetNumberOfArrays():
        output_point_data = output.GetPointData()
        output_point_data.CopyAllocate(source_point_data, len(point_coordinates))
        for point_id in range(source.num_points):
            output_point_data.CopyData(source_point_data, point_id, point_id)
    output.GetFieldData().DeepCopy(source.poly_data.GetFieldData())
    output.GetCellData().AddArray(labels)
    output.GetCellData().SetActiveScalars("boundary_id")
    return output


def _boundary_names(surface: SurfaceModel,
                    new_ids: tuple[int, ...],
                    names: Sequence[str] | None
    ) -> tuple[str, ...]:
    if names is not None:
        if len(names) != len(new_ids):
            raise CapGenerationError("boundary_names must match the number of openings")
        result = tuple(name.strip() for name in names)
        if any(not name for name in result):
            raise CapGenerationError("boundary names must not be empty")
    else:
        result = tuple(f"boundary_{boundary_id}" for boundary_id in new_ids)

    existing = {boundary.name for boundary in surface.boundaries.values()}
    if len(result) != len(set(result)) or existing.intersection(result):
        raise CapGenerationError("new boundary names must be unique")
    return result


def _boundary_sources(new_ids: tuple[int, ...],
                      source: BoundarySource,
                      boundary_sources: Sequence[BoundarySource] | None
    ) -> tuple[BoundarySource, ...]:
    if boundary_sources is None:
        return (BoundarySource(source),) * len(new_ids)
    if len(boundary_sources) != len(new_ids):
        raise CapGenerationError(
            "boundary_sources must match the number of openings"
        )
    try:
        return tuple(BoundarySource(value) for value in boundary_sources)
    except ValueError as error:
        raise CapGenerationError(
            "boundary_sources contains an unknown source"
        ) from error


def cap_openings(surface: SurfaceModel,
                 openings: Iterable[OpeningLoop] | None = None,
                 boundary_names: Sequence[str] | None = None,
                 source: BoundarySource = BoundarySource.ORIGINAL_OPENING,
                 boundary_sources: Sequence[BoundarySource] | None = None,
                 target_size: float | None = None
    ) -> CapResult:
    """Attach a separate labeled cap to each selected opening.

    The input surface is not modified. If ``openings`` is omitted, every
    detected opening is capped. Rim edges remain fixed while Gmsh adds cap
    interior points. By default, the target size is inferred from triangles
    adjacent to each opening.
    """

    input_report = validate_surface(surface)
    if input_report.num_non_manifold_edges:
        raise CapGenerationError("cannot cap a surface with non-manifold edges")
    if input_report.num_inconsistently_oriented_edges:
        raise CapGenerationError("cannot cap an inconsistently oriented surface")
    if input_report.num_degenerate_triangles:
        raise CapGenerationError("cannot cap a surface with degenerate triangles")
    if input_report.num_duplicate_triangles:
        raise CapGenerationError("cannot cap a surface with duplicate triangles")

    selected_openings = tuple(detect_openings(surface) if openings is None else openings)
    selected_edges, total_boundary_edges = _validate_opening_selection(
        surface, selected_openings
    )
    if not selected_openings:
        return CapResult(surface, (), {}, input_report)

    first_id = max(surface.boundaries, default=-1) + 1
    new_ids = tuple(range(first_id, first_id + len(selected_openings)))
    names = _boundary_names(surface, new_ids, boundary_names)
    sources = _boundary_sources(new_ids, source, boundary_sources)

    topology = build_edge_topology(surface)
    directed_surface_edges = {
        tuple(sorted((int(first), int(second)))): (int(first), int(second))
        for first, second in topology.directed_boundary_edges
    }

    cap_triangles: list[np.ndarray] = []
    cap_ids: list[np.ndarray] = []
    interior_point_blocks: list[np.ndarray] = []
    triangle_counts: dict[int, int] = {}
    for opening, boundary_id in zip(selected_openings, new_ids, strict=True):
        first_interior_point_id = surface.num_points + sum(
            len(points) for points in interior_point_blocks
        )
        cap_mesh = _remesh_opening(
            surface,
            opening,
            first_interior_point_id,
            target_size,
        )
        triangles = _orient_cap(
            cap_mesh.triangles,
            opening,
            directed_surface_edges,
        )
        interior_point_blocks.append(cap_mesh.interior_points)
        cap_triangles.append(triangles)
        cap_ids.append(np.full(len(triangles), boundary_id, dtype=np.int64))
        triangle_counts[boundary_id] = len(triangles)

    combined_triangles = np.vstack((surface.triangles(), *cap_triangles))
    combined_ids = np.concatenate((surface.boundary_ids(), *cap_ids))
    combined_points = np.vstack((surface.points(), *interior_point_blocks))

    boundaries = dict(surface.boundaries)
    for index, (boundary_id, name, boundary_source) in enumerate(
        zip(new_ids, names, sources, strict=True)
    ):
        boundaries[boundary_id] = Boundary(
            boundary_id=boundary_id,
            name=name,
            kind=BoundaryType.OTHER,
            source=boundary_source,
            color=_CAP_COLORS[index % len(_CAP_COLORS)],
        )

    capped = SurfaceModel(
        poly_data=_make_poly_data(
            surface,
            combined_points,
            combined_triangles,
            combined_ids,
        ),
        boundaries=boundaries,
        length_unit=surface.length_unit,
    )
    report = validate_surface(capped)
    expected_remaining_edges = total_boundary_edges - len(selected_edges)
    if report.num_boundary_edges != expected_remaining_edges:
        raise CapGenerationError("capping produced an unexpected open boundary")
    if (
        report.num_non_manifold_edges
        or report.num_inconsistently_oriented_edges
        or report.num_degenerate_triangles
        or report.num_duplicate_triangles
    ):
        invalid_counts = {
            "non-manifold edges": report.num_non_manifold_edges,
            "orientation issues": report.num_inconsistently_oriented_edges,
            "degenerate triangles": report.num_degenerate_triangles,
            "duplicate triangles": report.num_duplicate_triangles,
        }
        issues = [
            f"{name}={count}" for name, count in invalid_counts.items() if count
        ]
        raise CapGenerationError(
            "capping produced an invalid surface topology: " + ", ".join(issues)
        )

    return CapResult(capped, new_ids, triangle_counts, report)
