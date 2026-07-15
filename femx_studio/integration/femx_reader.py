"""Validate generated meshes through the public femx Python API."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True, slots=True)
class FemxMeshSummary:
    """Relevant information read back from a generated mesh."""

    path: Path
    dimension: int
    num_nodes: int
    num_elements: int
    physical_names: tuple[tuple[int, int, str], ...]
    boundary_element_counts: dict[str, int]


def validate_femx_mesh(path: str | Path,
                       boundary_names: Iterable[str],
                       volume_name: str = "fluid"
    ) -> FemxMeshSummary:
    """Read a mesh with femx and require named surface and volume groups."""

    import femx

    mesh_path = Path(path).expanduser().resolve()
    mesh = femx.Mesh.read(str(mesh_path))
    physical_names = tuple(
        (int(item["dimension"]), int(item["tag"]), str(item["name"]))
        for item in mesh.physical_names
    )

    names_by_dimension = {
        dimension: {name for dim, _, name in physical_names if dim == dimension}
        for dimension in range(mesh.dimension + 1)
    }
    expected_boundaries = tuple(boundary_names)
    missing_boundaries = set(expected_boundaries) - names_by_dimension.get(
        mesh.dimension - 1, set()
    )
    if missing_boundaries:
        raise RuntimeError(
            f"femx mesh is missing physical boundaries: {sorted(missing_boundaries)}"
        )
    if volume_name not in names_by_dimension.get(mesh.dimension, set()):
        raise RuntimeError(f"femx mesh is missing physical volume '{volume_name}'")

    boundary_counts: dict[str, int] = {}
    for name in expected_boundaries:
        boundary = mesh.boundary(name)
        if boundary.num_elements == 0:
            raise RuntimeError(f"femx boundary '{name}' contains no facets")
        boundary_counts[name] = int(boundary.num_elements)

    return FemxMeshSummary(
        path=mesh_path,
        dimension=int(mesh.dimension),
        num_nodes=int(mesh.num_nodes),
        num_elements=int(mesh.num_elements),
        physical_names=physical_names,
        boundary_element_counts=boundary_counts,
    )
