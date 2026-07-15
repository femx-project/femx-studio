"""Topology and geometry validation for triangular surfaces."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from vtk import vtkPolyDataConnectivityFilter

from femx_studio.model import SurfaceModel


@dataclass(frozen=True, slots=True)
class EdgeTopology:
    """Unique surface edges and their triangle incidence."""

    edges: np.ndarray
    incidence_counts: np.ndarray
    boundary_edges: np.ndarray
    directed_boundary_edges: np.ndarray
    non_manifold_edges: np.ndarray
    inconsistently_oriented_edges: np.ndarray


@dataclass(frozen=True, slots=True)
class SurfaceValidationReport:
    """Deterministic validation result for one triangular surface."""

    num_points: int
    num_triangles: int
    num_connected_components: int
    boundary_edges: np.ndarray
    non_manifold_edges: np.ndarray
    inconsistently_oriented_edges: np.ndarray
    degenerate_triangle_ids: np.ndarray
    duplicate_triangle_ids: np.ndarray
    area_tolerance: float

    @property
    def num_boundary_edges(self) -> int:
        return len(self.boundary_edges)

    @property
    def num_non_manifold_edges(self) -> int:
        return len(self.non_manifold_edges)

    @property
    def num_inconsistently_oriented_edges(self) -> int:
        return len(self.inconsistently_oriented_edges)

    @property
    def num_degenerate_triangles(self) -> int:
        return len(self.degenerate_triangle_ids)

    @property
    def num_duplicate_triangles(self) -> int:
        return len(self.duplicate_triangle_ids)

    @property
    def is_watertight(self) -> bool:
        return self.num_boundary_edges == 0 and self.num_non_manifold_edges == 0

    @property
    def is_valid_for_meshing(self) -> bool:
        return (
            self.is_watertight
            and self.num_connected_components == 1
            and self.num_inconsistently_oriented_edges == 0
            and self.num_degenerate_triangles == 0
            and self.num_duplicate_triangles == 0
        )


def build_edge_topology(surface: SurfaceModel) -> EdgeTopology:
    """Build edge incidence without relying on STL facet normals."""

    surface.validate()
    triangles = surface.triangles()
    directed_edges = np.concatenate(
        (
            triangles[:, [0, 1]],
            triangles[:, [1, 2]],
            triangles[:, [2, 0]],
        ),
        axis=0,
    )
    undirected_edges = np.sort(directed_edges, axis=1)
    edges, first_indices, inverse, counts = np.unique(
        undirected_edges,
        axis=0,
        return_index=True,
        return_inverse=True,
        return_counts=True,
    )

    boundary_mask = counts == 1
    non_manifold_mask = counts > 2

    # A consistently oriented manifold edge is traversed once in either
    # direction. A signed incidence of +/-2 means both cells use the same
    # direction and therefore have inconsistent orientation.
    signs = np.where(directed_edges[:, 0] < directed_edges[:, 1], 1, -1)
    signed_incidence = np.bincount(inverse, weights=signs, minlength=len(edges))
    inconsistent_mask = (counts == 2) & (np.abs(signed_incidence) == 2)

    return EdgeTopology(
        edges=edges,
        incidence_counts=counts,
        boundary_edges=edges[boundary_mask],
        directed_boundary_edges=directed_edges[first_indices[boundary_mask]],
        non_manifold_edges=edges[non_manifold_mask],
        inconsistently_oriented_edges=edges[inconsistent_mask],
    )


def _connected_component_count(surface: SurfaceModel) -> int:
    connectivity = vtkPolyDataConnectivityFilter()
    connectivity.SetInputData(surface.poly_data)
    connectivity.SetExtractionModeToAllRegions()
    connectivity.Update()
    return int(connectivity.GetNumberOfExtractedRegions())


def _degenerate_triangles(surface: SurfaceModel) -> tuple[np.ndarray, float]:
    points = surface.points()
    triangles = surface.triangles()
    corners = points[triangles]
    double_areas = np.linalg.norm(
        np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]),
        axis=1,
    )
    bounds = surface.poly_data.GetBounds()
    scale = max(
        bounds[1] - bounds[0],
        bounds[3] - bounds[2],
        bounds[5] - bounds[4],
        1.0,
    )
    area_tolerance = scale * scale * np.finfo(float).eps * 100.0
    return np.flatnonzero(double_areas <= 2.0 * area_tolerance), area_tolerance


def _duplicate_triangles(surface: SurfaceModel) -> np.ndarray:
    canonical = np.sort(surface.triangles(), axis=1)
    _, inverse, counts = np.unique(
        canonical,
        axis=0,
        return_inverse=True,
        return_counts=True,
    )
    duplicate_groups = np.flatnonzero(counts > 1)
    if duplicate_groups.size == 0:
        return np.empty(0, dtype=np.int64)
    return np.flatnonzero(np.isin(inverse, duplicate_groups))


def validate_surface(surface: SurfaceModel) -> SurfaceValidationReport:
    """Inspect topology and geometry required for opening and volume meshing."""

    surface.validate()
    topology = build_edge_topology(surface)
    degenerate_ids, area_tolerance = _degenerate_triangles(surface)
    return SurfaceValidationReport(
        num_points=surface.num_points,
        num_triangles=surface.num_triangles,
        num_connected_components=_connected_component_count(surface),
        boundary_edges=topology.boundary_edges,
        non_manifold_edges=topology.non_manifold_edges,
        inconsistently_oriented_edges=topology.inconsistently_oriented_edges,
        degenerate_triangle_ids=degenerate_ids,
        duplicate_triangle_ids=_duplicate_triangles(surface),
        area_tolerance=area_tolerance,
    )
