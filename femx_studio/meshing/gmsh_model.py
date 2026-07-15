"""Build a Gmsh discrete topology from a labeled VTK surface."""

from __future__ import annotations

from dataclasses import dataclass

import gmsh
import numpy as np

from femx_studio.model import SurfaceModel


@dataclass(frozen=True, slots=True)
class GmshModelEntities:
    """Entity and physical-tag mapping created for one surface model."""

    boundary_surfaces: dict[int, int]
    boundary_physical_tags: dict[int, int]
    volume: int
    volume_physical_tag: int


def _add_boundary_surface_meshes(surface: SurfaceModel) -> dict[int, int]:
    points = surface.points()
    triangles = surface.triangles()
    boundary_ids = surface.boundary_ids()

    next_node_tag = 1
    next_element_tag = 1
    surface_entities: dict[int, int] = {}

    for boundary_id in sorted(surface.boundaries):
        cell_ids = np.flatnonzero(boundary_ids == boundary_id)
        if cell_ids.size == 0:
            raise ValueError(f"boundary {boundary_id} contains no triangles")

        entity = gmsh.model.addDiscreteEntity(2)
        surface_entities[boundary_id] = entity

        used_points = np.unique(triangles[cell_ids].reshape(-1))
        node_tags = np.arange(
            next_node_tag,
            next_node_tag + used_points.size,
            dtype=np.uint64,
        )
        gmsh.model.mesh.addNodes(
            2,
            entity,
            node_tags,
            points[used_points].reshape(-1),
        )

        node_tag_by_point = np.zeros(surface.num_points, dtype=np.uint64)
        node_tag_by_point[used_points] = node_tags
        element_tags = np.arange(
            next_element_tag,
            next_element_tag + cell_ids.size,
            dtype=np.uint64,
        )
        connectivity = node_tag_by_point[triangles[cell_ids]].reshape(-1)
        gmsh.model.mesh.addElementsByType(
            entity,
            2,
            element_tags,
            connectivity,
        )

        next_node_tag += used_points.size
        next_element_tag += cell_ids.size

    return surface_entities


def build_discrete_volume(surface: SurfaceModel) -> GmshModelEntities:
    """Populate the current Gmsh model with a labeled closed surface.

    Each boundary starts as an independent discrete surface. Rim coordinates
    are intentionally duplicated during insertion, then merged with a tight
    tolerance before Gmsh constructs the shared curve topology.
    """

    surface.validate()
    surface_entities = _add_boundary_surface_meshes(surface)

    bounds = surface.poly_data.GetBounds()
    scale = max(
        bounds[1] - bounds[0],
        bounds[3] - bounds[2],
        bounds[5] - bounds[4],
        1.0,
    )
    gmsh.option.setNumber("Geometry.Tolerance", scale * 1.0e-12)
    gmsh.model.mesh.removeDuplicateNodes()

    # Keep annular wall surfaces intact. The input boundary labels already
    # provide the desired surface partition; only their shared curves are
    # reconstructed here.
    gmsh.model.mesh.createTopology(False, True)

    existing_surfaces = {tag for _, tag in gmsh.model.getEntities(2)}
    missing = set(surface_entities.values()) - existing_surfaces
    if missing:
        raise RuntimeError(f"Gmsh topology lost surface entities: {sorted(missing)}")

    surface_loop = gmsh.model.geo.addSurfaceLoop(list(surface_entities.values()))
    volume = gmsh.model.geo.addVolume([surface_loop])
    gmsh.model.geo.synchronize()

    boundary_physical_tags: dict[int, int] = {}
    for physical_tag, boundary_id in enumerate(sorted(surface.boundaries), start=1):
        boundary = surface.boundaries[boundary_id]
        entity = surface_entities[boundary_id]
        gmsh.model.addPhysicalGroup(2, [entity], physical_tag)
        gmsh.model.setPhysicalName(2, physical_tag, boundary.name)
        boundary_physical_tags[boundary_id] = physical_tag

    volume_physical_tag = 1
    gmsh.model.addPhysicalGroup(3, [volume], volume_physical_tag)
    gmsh.model.setPhysicalName(3, volume_physical_tag, "fluid")

    return GmshModelEntities(
        boundary_surfaces=surface_entities,
        boundary_physical_tags=boundary_physical_tags,
        volume=volume,
        volume_physical_tag=volume_physical_tag,
    )
