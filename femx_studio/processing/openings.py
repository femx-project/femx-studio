"""Order surface boundary edges into opening loops."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from femx_studio.model import SurfaceModel

from .validation import build_edge_topology


class OpeningDetectionError(RuntimeError):
    """Raised when boundary edges cannot form independent closed loops."""


@dataclass(frozen=True, slots=True)
class OpeningLoop:
    """One ordered boundary loop in original VTK point IDs."""

    point_ids: tuple[int, ...]
    perimeter: float
    approximate_area: float
    centroid: tuple[float, float, float]
    plane_normal: tuple[float, float, float]

    @property
    def num_edges(self) -> int:
        return len(self.point_ids)


def _adjacency(boundary_edges: np.ndarray) -> dict[int, set[int]]:
    adjacency: dict[int, set[int]] = {}
    for first, second in boundary_edges:
        a = int(first)
        b = int(second)
        adjacency.setdefault(a, set()).add(b)
        adjacency.setdefault(b, set()).add(a)
    return adjacency


def _connected_vertices(adjacency: dict[int, set[int]]) -> list[set[int]]:
    components: list[set[int]] = []
    unvisited = set(adjacency)
    while unvisited:
        start = min(unvisited)
        component: set[int] = set()
        pending = [start]
        while pending:
            current = pending.pop()
            if current in component:
                continue
            component.add(current)
            pending.extend(adjacency[current] - component)
        unvisited -= component
        components.append(component)
    return components


def _order_loop(component: set[int],
                adjacency: dict[int, set[int]]
    ) -> tuple[int, ...]:
    invalid_degrees = {
        point_id: len(adjacency[point_id])
        for point_id in component
        if len(adjacency[point_id]) != 2
    }
    if invalid_degrees:
        raise OpeningDetectionError(
            "boundary component is not a closed loop; "
            f"invalid point degrees: {invalid_degrees}"
        )

    start = min(component)
    ordered: list[int] = []
    previous: int | None = None
    current = start
    while True:
        if current in ordered:
            raise OpeningDetectionError("boundary loop visits a point more than once")
        ordered.append(current)
        candidates = sorted(adjacency[current] - ({previous} if previous is not None else set()))
        if not candidates:
            raise OpeningDetectionError("boundary loop terminates before closing")
        following = candidates[0]
        if following == start:
            break
        previous, current = current, following

    if len(ordered) != len(component):
        raise OpeningDetectionError("boundary component contains multiple coupled loops")
    return tuple(ordered)


def _loop_geometry(point_ids: tuple[int, ...],
                   points: np.ndarray
    ) -> tuple[float, float, tuple[float, float, float], tuple[float, float, float]]:
    coordinates = points[np.asarray(point_ids, dtype=np.int64)]
    following = np.roll(coordinates, -1, axis=0)
    perimeter = float(np.linalg.norm(following - coordinates, axis=1).sum())
    centroid_array = coordinates.mean(axis=0)

    # Newell's vector supplies a stable plane normal and projected area for
    # planar or mildly non-planar vascular openings. Its sign is arbitrary at
    # this stage and will be oriented when the cap is attached to the surface.
    area_vector = 0.5 * np.cross(coordinates, following).sum(axis=0)
    area = float(np.linalg.norm(area_vector))
    tolerance = max(perimeter * perimeter, 1.0) * np.finfo(float).eps * 100.0
    if area <= tolerance:
        raise OpeningDetectionError("boundary loop has negligible projected area")
    normal = area_vector / area
    return (
        perimeter,
        area,
        tuple(float(value) for value in centroid_array),
        tuple(float(value) for value in normal),
    )


def detect_openings(surface: SurfaceModel) -> tuple[OpeningLoop, ...]:
    """Detect and order all manifold boundary loops in a surface."""

    topology = build_edge_topology(surface)
    if len(topology.non_manifold_edges):
        raise OpeningDetectionError(
            "cannot detect openings on a surface with non-manifold edges"
        )
    if len(topology.boundary_edges) == 0:
        return ()

    adjacency = _adjacency(topology.boundary_edges)
    points = surface.points()
    loops: list[OpeningLoop] = []
    for component in _connected_vertices(adjacency):
        point_ids = _order_loop(component, adjacency)
        perimeter, area, centroid, normal = _loop_geometry(point_ids, points)
        loops.append(
            OpeningLoop(
                point_ids=point_ids,
                perimeter=perimeter,
                approximate_area=area,
                centroid=centroid,
                plane_normal=normal,
            )
        )

    loops.sort(key=lambda loop: min(loop.point_ids))
    return tuple(loops)
