"""Generate a first-order Gmsh tetrahedral mesh."""

from __future__ import annotations

import os
import math
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import gmsh

from studio.model import SurfaceModel

from .gmsh_model import build_discrete_volume
from .quality import minimum_tetrahedron_edge_length


class MeshGenerationError(RuntimeError):
    """Raised when Gmsh cannot produce the requested volume mesh."""


@dataclass(frozen=True, slots=True)
class MeshOptions:
    """MVP volume-mesh settings."""

    target_size: float | None = None

    def __post_init__(self) -> None:
        if self.target_size is not None and self.target_size <= 0.0:
            raise ValueError("target_size must be positive")


@dataclass(frozen=True, slots=True)
class GmshMeshSummary:
    """Summary captured before the Gmsh model is finalized."""

    output_path: Path
    num_nodes: int
    num_tetrahedra: int
    boundary_element_counts: dict[str, int]
    boundary_physical_tags: dict[str, int]
    volume_physical_tag: int
    log: tuple[str, ...]
    minimum_edge_length: float | None = None

    def __post_init__(self) -> None:
        if self.minimum_edge_length is not None and (
            not math.isfinite(self.minimum_edge_length)
            or self.minimum_edge_length <= 0.0
        ):
            raise ValueError("minimum_edge_length must be positive and finite")


def _element_count(dim: int, tag: int = -1) -> int:
    _, element_tags, _ = gmsh.model.mesh.getElements(dim, tag)
    return sum(len(tags) for tags in element_tags)


def _tetrahedron_count() -> int:
    element_types, element_tags, _ = gmsh.model.mesh.getElements(3)
    count = 0
    for element_type, tags in zip(element_types, element_tags, strict=True):
        name, dimension, order, _, _, _ = gmsh.model.mesh.getElementProperties(
            int(element_type)
        )
        if dimension != 3 or order != 1 or not name.lower().startswith("tetrahedron"):
            raise MeshGenerationError(
                f"unsupported generated volume element: {name} (order {order})"
            )
        count += len(tags)
    return count


def generate_mesh(
    surface: SurfaceModel, output_path: str | Path, options: MeshOptions | None = None
) -> GmshMeshSummary:
    """Generate and atomically write a labeled MSH 4.1 ASCII mesh."""

    surface.validate()
    options = options or MeshOptions()
    output = Path(output_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.stem}.{uuid4().hex}.tmp.msh")

    if gmsh.isInitialized():
        raise MeshGenerationError(
            "Gmsh is already initialized; mesh generation must own its process state"
        )

    gmsh.initialize()
    logger_started = False
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.MshFileVersion", 4.1)
        gmsh.option.setNumber("Mesh.Binary", 0)
        gmsh.option.setNumber("Mesh.ElementOrder", 1)
        gmsh.option.setNumber("Mesh.SaveAll", 0)
        if options.target_size is not None:
            gmsh.option.setNumber("Mesh.MeshSizeMin", options.target_size)
            gmsh.option.setNumber("Mesh.MeshSizeMax", options.target_size)

        gmsh.logger.start()
        logger_started = True
        gmsh.model.add("femx-studio-vessel")
        entities = build_discrete_volume(surface)
        gmsh.model.mesh.generate(3)

        num_tetrahedra = _tetrahedron_count()
        if num_tetrahedra == 0:
            raise MeshGenerationError("Gmsh generated no tetrahedra")
        minimum_edge_length = minimum_tetrahedron_edge_length()

        boundary_counts = {
            surface.boundaries[boundary_id].name: _element_count(2, entity)
            for boundary_id, entity in entities.boundary_surfaces.items()
        }
        if any(count == 0 for count in boundary_counts.values()):
            raise MeshGenerationError("a physical boundary contains no triangles")

        gmsh.write(str(temporary))
        log = tuple(gmsh.logger.get())
        os.replace(temporary, output)

        boundary_tags = {
            surface.boundaries[boundary_id].name: physical_tag
            for boundary_id, physical_tag in entities.boundary_physical_tags.items()
        }
        return GmshMeshSummary(
            output_path=output,
            num_nodes=len(gmsh.model.mesh.getNodes()[0]),
            num_tetrahedra=num_tetrahedra,
            boundary_element_counts=boundary_counts,
            boundary_physical_tags=boundary_tags,
            volume_physical_tag=entities.volume_physical_tag,
            log=log,
            minimum_edge_length=minimum_edge_length,
        )
    except MeshGenerationError:
        raise
    except Exception as error:
        raise MeshGenerationError(f"Gmsh mesh generation failed: {error}") from error
    finally:
        if logger_started:
            gmsh.logger.stop()
        gmsh.finalize()
        temporary.unlink(missing_ok=True)
