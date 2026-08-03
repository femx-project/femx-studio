"""Remesh a labeled discrete surface with a uniform target edge size."""

from __future__ import annotations

import math
from dataclasses import dataclass

import gmsh
import numpy as np
from vtk import vtkCellArray, vtkPoints, vtkPolyData
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray

from studio.model import SurfaceModel

from .openings import detect_openings
from .validation import SurfaceValidationReport, validate_surface


_FEATURE_ANGLE_RADIANS = math.radians(40.0)
_MINIMUM_SIZE_FACTOR = 0.90
_MAXIMUM_SIZE_FACTOR = 1.00
_DEFAULT_SMOOTHING_ITERATIONS = 3
_MAXIMUM_SMOOTHING_ITERATIONS = 5
_RELOCATE_ITERATIONS = 3


class SurfaceRemeshError(RuntimeError):
    """Raised when Gmsh cannot safely remesh a labeled surface."""


@dataclass(frozen=True, slots=True)
class SurfaceRemeshResult:
    """A remeshed surface and the settings and validation applied to it."""

    surface: SurfaceModel
    target_size: float
    smoothing_iterations: int
    input_num_triangles: int
    output_num_triangles: int
    validation: SurfaceValidationReport


def estimate_surface_target_size(surface: SurfaceModel) -> float:
    """Estimate a representative edge length from the current triangles."""

    triangles = surface.triangles()
    edges = np.concatenate(
        (
            triangles[:, [0, 1]],
            triangles[:, [1, 2]],
            triangles[:, [2, 0]],
        ),
        axis=0,
    )
    edges = np.unique(np.sort(edges, axis=1), axis=0)
    coordinates = surface.points()
    lengths = np.linalg.norm(
        coordinates[edges[:, 1]] - coordinates[edges[:, 0]],
        axis=1,
    )
    target_size = float(np.median(lengths))
    if not np.isfinite(target_size) or target_size <= 0.0:
        raise SurfaceRemeshError("surface has no valid edge length")
    return target_size


def _requested_target_size(
    surface: SurfaceModel, requested_size: float | None
) -> float:
    if requested_size is None:
        return estimate_surface_target_size(surface)
    if not np.isfinite(requested_size) or requested_size <= 0.0:
        raise SurfaceRemeshError("surface target size must be positive and finite")
    return float(requested_size)


def _requested_smoothing_iterations(iterations: int) -> int:
    if (
        isinstance(iterations, bool)
        or not isinstance(iterations, int)
        or not 0 <= iterations <= _MAXIMUM_SMOOTHING_ITERATIONS
    ):
        raise SurfaceRemeshError("surface smoothing must be an integer from 0 to 5")
    return iterations


def _add_labeled_surfaces(surface: SurfaceModel) -> dict[int, int]:
    """Insert one discrete Gmsh surface per boundary label.

    The return value maps original Gmsh element tags to boundary IDs. Duplicate
    rim nodes are merged afterwards, which lets Gmsh rebuild shared curves while
    retaining each application boundary as an independent surface partition.
    """

    points = surface.points()
    triangles = surface.triangles()
    boundary_ids = surface.boundary_ids()
    element_boundary_ids: dict[int, int] = {}
    next_node_tag = 1
    next_element_tag = 1

    for boundary_id in sorted(surface.boundaries):
        cell_ids = np.flatnonzero(boundary_ids == boundary_id)
        if not len(cell_ids):
            raise SurfaceRemeshError(f"boundary {boundary_id} contains no triangles")
        used_points = np.unique(triangles[cell_ids].reshape(-1))
        entity = gmsh.model.addDiscreteEntity(2)
        node_tags = np.arange(
            next_node_tag,
            next_node_tag + len(used_points),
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
            next_element_tag + len(cell_ids),
            dtype=np.uint64,
        )
        gmsh.model.mesh.addElementsByType(
            entity,
            2,
            element_tags,
            node_tag_by_point[triangles[cell_ids]].reshape(-1),
        )
        element_boundary_ids.update(
            (int(element_tag), boundary_id) for element_tag in element_tags
        )
        next_node_tag += len(used_points)
        next_element_tag += len(cell_ids)

    return element_boundary_ids


def _classified_surface_boundaries(
    element_boundary_ids: dict[int, int],
) -> dict[int, int]:
    """Map every reparametrized Gmsh surface back to one stable boundary ID."""

    surface_boundaries: dict[int, int] = {}
    for _, entity in gmsh.model.getEntities(2):
        element_blocks = gmsh.model.mesh.getElements(2, entity)[1]
        element_tags = [
            int(value)
            for block in element_blocks
            for value in np.asarray(block).reshape(-1)
        ]
        if not element_tags:
            raise SurfaceRemeshError(
                f"classified surface {entity} contains no source triangles"
            )
        try:
            boundary_ids = {
                element_boundary_ids[element_tag] for element_tag in element_tags
            }
        except KeyError as error:
            raise SurfaceRemeshError(
                "Gmsh classification lost an input surface triangle"
            ) from error
        if len(boundary_ids) != 1:
            raise SurfaceRemeshError(
                "Gmsh classification merged distinct boundary labels"
            )
        surface_boundaries[entity] = boundary_ids.pop()
    return surface_boundaries


def _extract_triangles(
    surface_boundaries: dict[int, int],
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    node_tags, node_coordinates, _ = gmsh.model.mesh.getNodes()
    coordinates_by_tag = {
        int(tag): coordinate
        for tag, coordinate in zip(
            node_tags,
            np.asarray(node_coordinates, dtype=float).reshape((-1, 3)),
            strict=True,
        )
    }
    triangle_tag_blocks: list[np.ndarray] = []
    boundary_id_blocks: list[np.ndarray] = []
    for entity, boundary_id in surface_boundaries.items():
        element_types, _, element_nodes = gmsh.model.mesh.getElements(2, entity)
        for element_type, connectivity in zip(
            element_types,
            element_nodes,
            strict=True,
        ):
            name, dimension, order, num_nodes, _, _ = (
                gmsh.model.mesh.getElementProperties(int(element_type))
            )
            if dimension != 2 or order != 1 or num_nodes != 3:
                raise SurfaceRemeshError(
                    f"unsupported remeshed element: {name} (order {order})"
                )
            triangles = np.asarray(connectivity, dtype=np.int64).reshape((-1, 3))
            triangle_tag_blocks.append(triangles)
            boundary_id_blocks.append(
                np.full(len(triangles), boundary_id, dtype=np.int64)
            )
    if not triangle_tag_blocks:
        raise SurfaceRemeshError("Gmsh generated no surface triangles")

    triangle_node_tags = np.vstack(triangle_tag_blocks)
    boundary_ids = np.concatenate(boundary_id_blocks)
    used_node_tags = np.unique(triangle_node_tags.reshape(-1))
    output_id_by_tag = {
        int(node_tag): point_id for point_id, node_tag in enumerate(used_node_tags)
    }
    try:
        points = np.asarray(
            [coordinates_by_tag[int(node_tag)] for node_tag in used_node_tags],
            dtype=float,
        )
        triangles = np.asarray(
            [
                [output_id_by_tag[int(node_tag)] for node_tag in triangle]
                for triangle in triangle_node_tags
            ],
            dtype=np.int64,
        )
    except KeyError as error:
        raise SurfaceRemeshError(
            "remeshed triangle references an unknown Gmsh node"
        ) from error
    return points, triangles, boundary_ids


def _make_poly_data(
    source: SurfaceModel,
    points_array: np.ndarray,
    triangles: np.ndarray,
    boundary_ids: np.ndarray,
) -> vtkPolyData:
    points = vtkPoints()
    points.SetData(numpy_to_vtk(points_array, deep=True))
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
    output.GetFieldData().DeepCopy(source.poly_data.GetFieldData())
    output.GetCellData().AddArray(labels)
    output.GetCellData().SetActiveScalars("boundary_id")
    return output


def _validate_input(surface: SurfaceModel) -> SurfaceValidationReport:
    report = validate_surface(surface)
    invalid_counts = {
        "non-manifold edges": report.num_non_manifold_edges,
        "orientation issues": report.num_inconsistently_oriented_edges,
        "degenerate triangles": report.num_degenerate_triangles,
        "duplicate triangles": report.num_duplicate_triangles,
    }
    issues = [f"{name}={count}" for name, count in invalid_counts.items() if count]
    if issues:
        raise SurfaceRemeshError(
            "cannot remesh an invalid surface: " + ", ".join(issues)
        )
    return report


def remesh_surface(
    surface: SurfaceModel,
    target_size: float | None = None,
    smoothing_iterations: int = _DEFAULT_SMOOTHING_ITERATIONS,
) -> SurfaceRemeshResult:
    """Remesh the whole surface around a uniform target while retaining labels.

    ``target_size=None`` infers a representative size from the current surface.
    Existing wall and cap labels seed separate Gmsh discrete surfaces, so their
    shared curves are resampled together without merging the labels. Gmsh's
    sizing field is limited to 90% through 100% of the requested target.
    ``smoothing_iterations`` controls Gmsh's generation-time smoothing from 0
    (off) through 5; the final nodes are then relocated to reduce stretched
    triangles.
    """

    input_report = _validate_input(surface)
    mesh_size = _requested_target_size(surface, target_size)
    smoothing = _requested_smoothing_iterations(smoothing_iterations)
    input_openings = detect_openings(surface)
    if gmsh.isInitialized():
        raise SurfaceRemeshError(
            "Gmsh is already initialized; surface remeshing must own its process state"
        )

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.ElementOrder", 1)
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        gmsh.option.setNumber(
            "Mesh.MeshSizeMin",
            mesh_size * _MINIMUM_SIZE_FACTOR,
        )
        gmsh.option.setNumber(
            "Mesh.MeshSizeMax",
            mesh_size * _MAXIMUM_SIZE_FACTOR,
        )
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
        gmsh.option.setNumber("Mesh.Smoothing", smoothing)
        gmsh.model.add("femx-studio-surface-remesh")
        element_boundary_ids = _add_labeled_surfaces(surface)

        bounds = surface.poly_data.GetBounds()
        scale = max(
            bounds[1] - bounds[0],
            bounds[3] - bounds[2],
            bounds[5] - bounds[4],
            1.0,
        )
        gmsh.option.setNumber("Geometry.Tolerance", scale * 1.0e-12)
        gmsh.model.mesh.removeDuplicateNodes()
        gmsh.model.mesh.createTopology(False, True)
        gmsh.model.mesh.classifySurfaces(
            angle=_FEATURE_ANGLE_RADIANS,
            boundary=True,
            # The imported boundary labels already define the wall and caps.
            # Forcing single-map patches can add artificial curves and points
            # that constrain coarse remeshing around an otherwise smooth rim.
            forReparametrization=False,
            curveAngle=math.pi,
            exportDiscrete=True,
        )
        surface_boundaries = _classified_surface_boundaries(element_boundary_ids)
        gmsh.model.mesh.createGeometry()
        gmsh.model.mesh.generate(2)
        gmsh.model.mesh.optimize(
            "Relocate2D",
            force=True,
            niter=_RELOCATE_ITERATIONS,
        )
        points, triangles, boundary_ids = _extract_triangles(surface_boundaries)
    except SurfaceRemeshError:
        raise
    except Exception as error:
        raise SurfaceRemeshError(f"Gmsh surface remeshing failed: {error}") from error
    finally:
        gmsh.finalize()

    remeshed = SurfaceModel(
        poly_data=_make_poly_data(surface, points, triangles, boundary_ids),
        boundaries=surface.boundaries,
        length_unit=surface.length_unit,
    )
    report = validate_surface(remeshed)
    output_openings = detect_openings(remeshed)
    invalid_counts = {
        "non-manifold edges": report.num_non_manifold_edges,
        "orientation issues": report.num_inconsistently_oriented_edges,
        "degenerate triangles": report.num_degenerate_triangles,
        "duplicate triangles": report.num_duplicate_triangles,
    }
    issues = [f"{name}={count}" for name, count in invalid_counts.items() if count]
    if report.num_connected_components != input_report.num_connected_components:
        issues.append(
            "connected components changed "
            f"from {input_report.num_connected_components} "
            f"to {report.num_connected_components}"
        )
    if len(output_openings) != len(input_openings):
        issues.append(
            f"opening count changed from {len(input_openings)} "
            f"to {len(output_openings)}"
        )
    if issues:
        raise SurfaceRemeshError(
            "remeshing produced an invalid surface: " + ", ".join(issues)
        )

    return SurfaceRemeshResult(
        surface=remeshed,
        target_size=mesh_size,
        smoothing_iterations=smoothing,
        input_num_triangles=surface.num_triangles,
        output_num_triangles=remeshed.num_triangles,
        validation=report,
    )
