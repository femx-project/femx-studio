"""Small deterministic meshes used by the test suite."""

from __future__ import annotations

import math

import numpy as np
from vtk import vtkCellArray, vtkIntArray, vtkPoints, vtkPolyData
from vtk.util.numpy_support import numpy_to_vtk

from femx_studio.model import Boundary, BoundarySource, BoundaryType, SurfaceModel


def surface_from_triangles(points: list[tuple[float, float, float]],
                           triangles: list[tuple[int, int, int]]
    ) -> SurfaceModel:
    """Build a single-boundary surface for topology failure tests."""

    vtk_points = vtkPoints()
    vtk_points.SetData(numpy_to_vtk(np.asarray(points, dtype=float), deep=True))
    polygons = vtkCellArray()
    for triangle in triangles:
        polygons.InsertNextCell(3, triangle)
    labels = vtkIntArray()
    labels.SetName("boundary_id")
    labels.SetNumberOfTuples(len(triangles))
    labels.Fill(0)
    poly_data = vtkPolyData()
    poly_data.SetPoints(vtk_points)
    poly_data.SetPolys(polygons)
    poly_data.GetCellData().AddArray(labels)
    return SurfaceModel(
        poly_data,
        {
            0: Boundary(
                0,
                "wall",
                BoundaryType.WALL,
                BoundarySource.SYNTHETIC,
            )
        },
    )


def cylinder_surface(resolution: int = 24,
                     radius: float = 1.0,
                     length: float = 2.0,
                     cap_bottom: bool = True,
                     cap_top: bool = True
    ) -> SurfaceModel:
    """Return an outward-oriented cylinder with optional labeled caps."""

    if resolution < 3:
        raise ValueError("resolution must be at least three")

    coordinates: list[tuple[float, float, float]] = []
    for z in (0.0, length):
        for index in range(resolution):
            angle = 2.0 * math.pi * index / resolution
            coordinates.append((radius * math.cos(angle), radius * math.sin(angle), z))

    triangles: list[tuple[int, int, int]] = []
    boundary_ids: list[int] = []
    for index in range(resolution):
        following = (index + 1) % resolution
        bottom = index
        bottom_next = following
        top = resolution + index
        top_next = resolution + following
        triangles.extend(
            [
                (bottom, bottom_next, top),
                (bottom_next, top_next, top),
            ]
        )
        boundary_ids.extend([0, 0])

    boundaries = {
        0: Boundary(
            0,
            "wall",
            BoundaryType.WALL,
            BoundarySource.SYNTHETIC,
            (0.7, 0.7, 0.7),
        )
    }
    if cap_bottom:
        bottom_center = len(coordinates)
        coordinates.append((0.0, 0.0, 0.0))
        for index in range(resolution):
            following = (index + 1) % resolution
            triangles.append((bottom_center, following, index))
            boundary_ids.append(1)
        boundaries[1] = Boundary(
            1,
            "inlet",
            BoundaryType.INLET,
            BoundarySource.SYNTHETIC,
            (0.9, 0.2, 0.2),
        )
    if cap_top:
        top_boundary_id = 2 if cap_bottom else 1
        top_center = len(coordinates)
        coordinates.append((0.0, 0.0, length))
        for index in range(resolution):
            following = (index + 1) % resolution
            triangles.append(
                (top_center, resolution + index, resolution + following)
            )
            boundary_ids.append(top_boundary_id)
        boundaries[top_boundary_id] = Boundary(
            top_boundary_id,
            "outlet",
            BoundaryType.OUTLET,
            BoundarySource.SYNTHETIC,
            (0.2, 0.4, 0.9),
        )

    points = vtkPoints()
    points.SetData(numpy_to_vtk(np.asarray(coordinates), deep=True))
    polygons = vtkCellArray()
    for triangle in triangles:
        polygons.InsertNextCell(3, triangle)

    labels = vtkIntArray()
    labels.SetName("boundary_id")
    labels.SetNumberOfTuples(len(boundary_ids))
    for index, value in enumerate(boundary_ids):
        labels.SetValue(index, value)

    poly_data = vtkPolyData()
    poly_data.SetPoints(points)
    poly_data.SetPolys(polygons)
    poly_data.GetCellData().AddArray(labels)

    return SurfaceModel(
        poly_data=poly_data,
        boundaries=boundaries,
        length_unit="m",
    )


def capped_cylinder_surface(resolution: int = 24,
                            radius: float = 1.0,
                            length: float = 2.0
    ) -> SurfaceModel:
    """Return an outward-oriented cylinder with two labeled caps."""

    return cylinder_surface(resolution, radius, length)


def open_cylinder_surface(resolution: int = 24,
                          radius: float = 1.0,
                          length: float = 2.0
    ) -> SurfaceModel:
    """Return an outward-oriented cylinder with two open ends."""

    return cylinder_surface(
        resolution,
        radius,
        length,
        cap_bottom=False,
        cap_top=False,
    )
