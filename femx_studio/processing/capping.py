"""Triangulate opening loops and attach labeled caps to a surface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np
from vtk import vtkCellArray, vtkContourTriangulator, vtkPoints, vtkPolyData
from vtk.util.numpy_support import (
    numpy_to_vtk,
    numpy_to_vtkIdTypeArray,
    vtk_to_numpy,
)

from femx_studio.model import Boundary, BoundarySource, BoundaryType, SurfaceModel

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


_CAP_COLORS = (
    (0.90, 0.25, 0.25),
    (0.20, 0.45, 0.90),
    (0.25, 0.70, 0.35),
    (0.80, 0.55, 0.20),
    (0.65, 0.35, 0.80),
)


def _loop_edges(point_ids: tuple[int, ...]) -> set[tuple[int, int]]:
    return {
        tuple(sorted((point_id, point_ids[(index + 1) % len(point_ids)])))
        for index, point_id in enumerate(point_ids)
    }


def _validate_opening_selection(
    surface: SurfaceModel,
    openings: tuple[OpeningLoop, ...],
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


def _triangulate_loop(surface: SurfaceModel, opening: OpeningLoop) -> np.ndarray:
    lines = vtkCellArray()
    for index, point_id in enumerate(opening.point_ids):
        following = opening.point_ids[(index + 1) % opening.num_edges]
        lines.InsertNextCell(2, (point_id, following))

    contour = vtkPolyData()
    contour.SetPoints(surface.poly_data.GetPoints())
    contour.SetLines(lines)

    triangulator = vtkContourTriangulator()
    triangulator.SetInputData(contour)
    triangulator.TriangulationErrorDisplayOff()
    triangulator.Update()
    output = triangulator.GetOutput()

    if triangulator.GetTriangulationError() or output.GetNumberOfPolys() == 0:
        raise CapGenerationError("VTK failed to triangulate an opening loop")
    if output.GetNumberOfPoints() != surface.num_points:
        raise CapGenerationError("cap triangulation changed the surface point indexing")

    offsets = np.asarray(
        vtk_to_numpy(output.GetPolys().GetOffsetsArray()), dtype=np.int64
    )
    if np.any(np.diff(offsets) != 3):
        raise CapGenerationError("cap triangulation produced a non-triangle polygon")
    triangles = np.asarray(
        vtk_to_numpy(output.GetPolys().GetConnectivityArray()), dtype=np.int64
    ).reshape((-1, 3))

    if len(triangles) != opening.num_edges - 2:
        raise CapGenerationError(
            "cap triangulation did not produce the expected simple-loop topology"
        )
    if not set(np.unique(triangles)).issubset(opening.point_ids):
        raise CapGenerationError("cap triangulation introduced points outside the opening")
    return triangles.copy()


def _orient_cap(
    triangles: np.ndarray,
    opening: OpeningLoop,
    directed_surface_edges: dict[tuple[int, int], tuple[int, int]],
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


def _make_poly_data(
    source: SurfaceModel,
    triangles: np.ndarray,
    boundary_ids: np.ndarray,
) -> vtkPolyData:
    points = vtkPoints()
    points.DeepCopy(source.poly_data.GetPoints())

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
    output.GetPointData().DeepCopy(source.poly_data.GetPointData())
    output.GetFieldData().DeepCopy(source.poly_data.GetFieldData())
    output.GetCellData().AddArray(labels)
    output.GetCellData().SetActiveScalars("boundary_id")
    return output


def _boundary_names(
    surface: SurfaceModel,
    new_ids: tuple[int, ...],
    names: Sequence[str] | None,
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


def cap_openings(
    surface: SurfaceModel,
    openings: Iterable[OpeningLoop] | None = None,
    boundary_names: Sequence[str] | None = None,
    source: BoundarySource = BoundarySource.ORIGINAL_OPENING,
) -> CapResult:
    """Attach a separate labeled cap to each selected opening.

    The input surface is not modified. If ``openings`` is omitted, every
    detected opening is capped.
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

    topology = build_edge_topology(surface)
    directed_surface_edges = {
        tuple(sorted((int(first), int(second)))): (int(first), int(second))
        for first, second in topology.directed_boundary_edges
    }

    cap_triangles: list[np.ndarray] = []
    cap_ids: list[np.ndarray] = []
    triangle_counts: dict[int, int] = {}
    for opening, boundary_id in zip(selected_openings, new_ids, strict=True):
        triangles = _orient_cap(
            _triangulate_loop(surface, opening),
            opening,
            directed_surface_edges,
        )
        cap_triangles.append(triangles)
        cap_ids.append(np.full(len(triangles), boundary_id, dtype=np.int64))
        triangle_counts[boundary_id] = len(triangles)

    combined_triangles = np.vstack((surface.triangles(), *cap_triangles))
    combined_ids = np.concatenate((surface.boundary_ids(), *cap_ids))

    boundaries = dict(surface.boundaries)
    for index, (boundary_id, name) in enumerate(zip(new_ids, names, strict=True)):
        boundaries[boundary_id] = Boundary(
            boundary_id=boundary_id,
            name=name,
            kind=BoundaryType.OTHER,
            source=source,
            color=_CAP_COLORS[index % len(_CAP_COLORS)],
        )

    capped = SurfaceModel(
        poly_data=_make_poly_data(surface, combined_triangles, combined_ids),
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
        raise CapGenerationError("capping produced an invalid surface topology")

    return CapResult(capped, new_ids, triangle_counts, report)
