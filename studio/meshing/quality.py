"""Geometric quality measures captured from the active Gmsh model."""

from __future__ import annotations

import math

import gmsh
import numpy as np


_TETRAHEDRON_EDGES = (
    (0, 1),
    (0, 2),
    (0, 3),
    (1, 2),
    (1, 3),
    (2, 3),
)


def minimum_tetrahedron_edge_length() -> float:
    """Return the shortest edge in a first-order tetrahedral Gmsh mesh."""

    node_tags, coordinates, _ = gmsh.model.mesh.getNodes()
    node_tags = np.asarray(node_tags, dtype=np.int64)
    coordinates = np.asarray(coordinates, dtype=float).reshape((-1, 3))
    if not len(node_tags):
        raise ValueError("mesh contains no nodes")

    order = np.argsort(node_tags)
    sorted_tags = node_tags[order]
    sorted_coordinates = coordinates[order]
    element_types, _, node_blocks = gmsh.model.mesh.getElements(3)
    minimum = math.inf

    for element_type, nodes in zip(element_types, node_blocks, strict=True):
        name, dimension, element_order, num_nodes, _, _ = (
            gmsh.model.mesh.getElementProperties(int(element_type))
        )
        if (
            dimension != 3
            or element_order != 1
            or num_nodes != 4
            or not name.lower().startswith("tetrahedron")
        ):
            raise ValueError(
                f"unsupported volume element for mesh metrics: {name} "
                f"(order {element_order})"
            )

        connectivity = np.asarray(nodes, dtype=np.int64).reshape((-1, 4))
        positions = np.searchsorted(sorted_tags, connectivity)
        if np.any(positions >= len(sorted_tags)) or not np.array_equal(
            sorted_tags[positions], connectivity
        ):
            raise ValueError("tetrahedron references an unknown mesh node")
        tetrahedra = sorted_coordinates[positions]
        for first, second in _TETRAHEDRON_EDGES:
            lengths = np.linalg.norm(
                tetrahedra[:, first] - tetrahedra[:, second],
                axis=1,
            )
            if len(lengths):
                minimum = min(minimum, float(lengths.min()))

    if not math.isfinite(minimum) or minimum <= 0.0:
        raise ValueError("mesh has no positive tetrahedron edge length")
    return minimum
