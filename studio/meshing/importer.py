"""Import an existing labeled Gmsh tetrahedral volume mesh."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import gmsh
import numpy as np
from vtk import vtkCellArray, vtkPoints, vtkPolyData
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray

from studio.model import Boundary, BoundarySource, SurfaceModel

from .generator import GmshMeshSummary
from .quality import minimum_tetrahedron_edge_length


class GmshMeshImportError(RuntimeError):
    """Raised when an existing MSH file cannot be used for forward CFD."""


@dataclass(frozen=True, slots=True)
class ImportedGmshMesh:
    """Imported CFD mesh and its labeled exterior surface."""

    surface: SurfaceModel
    summary: GmshMeshSummary


_BOUNDARY_COLORS = (
    (0.72, 0.72, 0.76),
    (0.89, 0.32, 0.26),
    (0.20, 0.55, 0.86),
    (0.28, 0.72, 0.48),
    (0.91, 0.68, 0.22),
    (0.63, 0.42, 0.82),
)


def _element_blocks(
    dimension: int, entity: int = -1
) -> tuple[list[np.ndarray], list[np.ndarray]]:
    element_types, element_tags, node_tags = gmsh.model.mesh.getElements(
        dimension,
        entity,
    )
    tag_blocks: list[np.ndarray] = []
    node_blocks: list[np.ndarray] = []
    for element_type, tags, nodes in zip(
        element_types,
        element_tags,
        node_tags,
        strict=True,
    ):
        name, element_dimension, order, num_nodes, _, _ = (
            gmsh.model.mesh.getElementProperties(int(element_type))
        )
        expected_nodes = 3 if dimension == 2 else 4
        expected_name = "triangle" if dimension == 2 else "tetrahedron"
        if (
            element_dimension != dimension
            or order != 1
            or num_nodes != expected_nodes
            or not name.lower().startswith(expected_name)
        ):
            raise GmshMeshImportError(
                f"unsupported {dimension}D element: {name} (order {order})"
            )
        tag_block = np.asarray(tags, dtype=np.int64)
        node_block = np.asarray(nodes, dtype=np.int64).reshape((-1, expected_nodes))
        if len(tag_block) != len(node_block):
            raise GmshMeshImportError("Gmsh element connectivity is inconsistent")
        tag_blocks.append(tag_block)
        node_blocks.append(node_block)
    return tag_blocks, node_blocks


def _surface_model(
    length_unit: str, boundary_records: list[tuple[int, str, np.ndarray]]
) -> SurfaceModel:
    all_triangles = np.vstack([triangles for _, _, triangles in boundary_records])
    surface_node_tags = np.unique(all_triangles)
    node_tags, coordinates, _ = gmsh.model.mesh.getNodes()
    node_tags = np.asarray(node_tags, dtype=np.int64)
    coordinates = np.asarray(coordinates, dtype=float).reshape((-1, 3))
    order = np.argsort(node_tags)
    sorted_tags = node_tags[order]
    positions = np.searchsorted(sorted_tags, surface_node_tags)
    if np.any(positions >= len(sorted_tags)) or not np.array_equal(
        sorted_tags[positions], surface_node_tags
    ):
        raise GmshMeshImportError("surface references an unknown Gmsh node")
    points_array = coordinates[order[positions]]

    local_triangles = np.searchsorted(
        surface_node_tags,
        all_triangles.reshape(-1),
    ).reshape((-1, 3))
    boundary_ids = np.concatenate(
        [
            np.full(len(triangles), physical_tag, dtype=np.int32)
            for physical_tag, _, triangles in boundary_records
        ]
    )

    points = vtkPoints()
    points.SetData(numpy_to_vtk(points_array, deep=True))
    polygons = vtkCellArray()
    offsets = np.arange(
        0,
        3 * (len(local_triangles) + 1),
        3,
        dtype=np.int64,
    )
    polygons.SetData(
        numpy_to_vtkIdTypeArray(offsets, deep=True),
        numpy_to_vtkIdTypeArray(local_triangles.reshape(-1), deep=True),
    )
    labels = numpy_to_vtk(boundary_ids, deep=True)
    labels.SetName("boundary_id")

    poly_data = vtkPolyData()
    poly_data.SetPoints(points)
    poly_data.SetPolys(polygons)
    poly_data.GetCellData().AddArray(labels)
    poly_data.GetCellData().SetActiveScalars("boundary_id")
    boundaries = {
        physical_tag: Boundary(
            boundary_id=physical_tag,
            name=name,
            source=BoundarySource.IMPORTED_SURFACE,
            color=_BOUNDARY_COLORS[index % len(_BOUNDARY_COLORS)],
        )
        for index, (physical_tag, name, _) in enumerate(boundary_records)
    }
    return SurfaceModel(poly_data, boundaries, length_unit)


def load_gmsh_mesh(path: str | Path, length_unit: str = "mm") -> ImportedGmshMesh:
    """Read a first-order tetrahedral MSH with labeled physical surfaces."""

    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise GmshMeshImportError(f"Gmsh mesh does not exist: {source}")
    if gmsh.isInitialized():
        raise GmshMeshImportError(
            "Gmsh is already initialized; mesh import must own its process state"
        )

    gmsh.initialize()
    logger_started = False
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.logger.start()
        logger_started = True
        gmsh.open(str(source))

        tetrahedron_tags, _ = _element_blocks(3)
        num_tetrahedra = sum(len(block) for block in tetrahedron_tags)
        if num_tetrahedra == 0:
            raise GmshMeshImportError("Gmsh mesh contains no tetrahedra")
        minimum_edge_length = minimum_tetrahedron_edge_length()

        volume_groups = [
            int(tag)
            for dimension, tag in gmsh.model.getPhysicalGroups(3)
            if dimension == 3
        ]
        if len(volume_groups) != 1:
            raise GmshMeshImportError(
                "Gmsh mesh must contain exactly one physical volume"
            )

        surface_groups = sorted(
            int(tag)
            for dimension, tag in gmsh.model.getPhysicalGroups(2)
            if dimension == 2
        )
        if not surface_groups:
            raise GmshMeshImportError(
                "Gmsh mesh contains no physical surface boundary tags"
            )

        boundary_records: list[tuple[int, str, np.ndarray]] = []
        boundary_counts: dict[str, int] = {}
        boundary_tags: dict[str, int] = {}
        owned_entities: set[int] = set()
        for physical_tag in surface_groups:
            name = gmsh.model.getPhysicalName(2, physical_tag).strip()
            if not name:
                raise GmshMeshImportError(
                    f"physical surface {physical_tag} has no name; "
                    "name every CFD boundary in Gmsh before importing"
                )
            if name in boundary_tags:
                raise GmshMeshImportError(
                    f"Gmsh physical surface names must be unique: {name}"
                )
            entities = tuple(
                int(entity)
                for entity in gmsh.model.getEntitiesForPhysicalGroup(
                    2,
                    physical_tag,
                )
            )
            overlapping = owned_entities.intersection(entities)
            if overlapping:
                raise GmshMeshImportError(
                    "a Gmsh surface entity belongs to multiple physical groups"
                )
            owned_entities.update(entities)
            triangles = [
                block
                for entity in entities
                for block in _element_blocks(2, entity)[1]
                if len(block)
            ]
            if not triangles:
                raise GmshMeshImportError(
                    f"physical surface '{name}' contains no triangles"
                )
            combined = np.vstack(triangles)
            boundary_records.append((physical_tag, name, combined))
            boundary_counts[name] = len(combined)
            boundary_tags[name] = physical_tag

        surface = _surface_model(length_unit, boundary_records)
        log = tuple(gmsh.logger.get())
        summary = GmshMeshSummary(
            output_path=source,
            num_nodes=len(gmsh.model.mesh.getNodes()[0]),
            num_tetrahedra=num_tetrahedra,
            boundary_element_counts=boundary_counts,
            boundary_physical_tags=boundary_tags,
            volume_physical_tag=volume_groups[0],
            log=log,
            minimum_edge_length=minimum_edge_length,
        )
        return ImportedGmshMesh(surface, summary)
    except GmshMeshImportError:
        raise
    except Exception as error:
        raise GmshMeshImportError(
            f"failed to import Gmsh mesh '{source}': {error}"
        ) from error
    finally:
        if logger_started:
            gmsh.logger.stop()
        gmsh.finalize()
