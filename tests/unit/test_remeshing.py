"""Whole-surface remeshing tests."""

import gmsh
import numpy as np
import pytest

from studio.processing import (
    SurfaceRemeshError,
    detect_openings,
    estimate_surface_target_size,
    remesh_surface,
)
from tests.helpers import capped_cylinder_surface, open_cylinder_surface


def _unique_edge_lengths(surface) -> np.ndarray:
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
    points = surface.points()
    return np.linalg.norm(points[edges[:, 1]] - points[edges[:, 0]], axis=1)


def test_remeshes_closed_labeled_surface_to_requested_size() -> None:
    source = capped_cylinder_surface(resolution=12)

    result = remesh_surface(source, target_size=0.35)

    assert result.target_size == pytest.approx(0.35)
    assert result.smoothing_iterations == 3
    assert result.input_num_triangles == source.num_triangles
    assert result.output_num_triangles > source.num_triangles
    assert result.validation.is_valid_for_meshing
    assert result.surface.boundaries == source.boundaries
    assert set(result.surface.boundary_ids()) == {0, 1, 2}
    assert np.median(_unique_edge_lengths(result.surface)) == pytest.approx(
        0.35,
        rel=0.25,
    )


def test_remeshes_open_surface_without_closing_its_openings() -> None:
    source = open_cylinder_surface(resolution=12)

    result = remesh_surface(source, target_size=0.4)

    assert len(detect_openings(source)) == 2
    assert len(detect_openings(result.surface)) == 2
    assert result.validation.num_boundary_edges > 0
    assert result.validation.num_non_manifold_edges == 0
    assert result.validation.num_inconsistently_oriented_edges == 0


def test_remesh_does_not_force_artificial_reparametrization_partitions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: list[bool] = []
    classify_surfaces = gmsh.model.mesh.classifySurfaces

    def record_classification(*args, **kwargs):
        observed.append(kwargs["forReparametrization"])
        return classify_surfaces(*args, **kwargs)

    monkeypatch.setattr(gmsh.model.mesh, "classifySurfaces", record_classification)

    remesh_surface(capped_cylinder_surface(resolution=12), target_size=0.35)

    assert observed == [False]


def test_remesh_configures_generation_smoothing_and_relocates_final_nodes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed_options: dict[str, list[float]] = {}
    observed: list[tuple[str, bool, int]] = []
    set_number = gmsh.option.setNumber
    optimize = gmsh.model.mesh.optimize

    def record_option(name: str, value: float) -> None:
        observed_options.setdefault(name, []).append(value)
        set_number(name, value)

    def record_optimization(
        method: str = "",
        force: bool = False,
        niter: int = 1,
        dimTags=(),
    ) -> None:
        observed.append((method, force, niter))
        optimize(method, force, niter, dimTags)

    monkeypatch.setattr(gmsh.option, "setNumber", record_option)
    monkeypatch.setattr(gmsh.model.mesh, "optimize", record_optimization)

    remesh_surface(capped_cylinder_surface(resolution=12), target_size=0.35)

    assert observed_options["Mesh.Smoothing"] == [3]
    assert observed == [("Relocate2D", True, 3)]


def test_remesh_can_disable_generation_smoothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed_options: dict[str, list[float]] = {}
    observed: list[tuple[str, int]] = []
    set_number = gmsh.option.setNumber
    optimize = gmsh.model.mesh.optimize

    def record_option(name: str, value: float) -> None:
        observed_options.setdefault(name, []).append(value)
        set_number(name, value)

    def record_optimization(
        method: str = "",
        force: bool = False,
        niter: int = 1,
        dimTags=(),
    ) -> None:
        observed.append((method, niter))
        optimize(method, force, niter, dimTags)

    monkeypatch.setattr(gmsh.option, "setNumber", record_option)
    monkeypatch.setattr(gmsh.model.mesh, "optimize", record_optimization)

    result = remesh_surface(
        capped_cylinder_surface(resolution=12),
        target_size=0.35,
        smoothing_iterations=0,
    )

    assert result.smoothing_iterations == 0
    assert observed_options["Mesh.Smoothing"] == [0]
    assert observed == [("Relocate2D", 3)]


def test_remesh_limits_gmsh_sizing_field_around_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, list[float]] = {}
    set_number = gmsh.option.setNumber

    def record_option(name: str, value: float) -> None:
        observed.setdefault(name, []).append(value)
        set_number(name, value)

    monkeypatch.setattr(gmsh.option, "setNumber", record_option)

    remesh_surface(capped_cylinder_surface(resolution=12), target_size=0.35)

    assert observed["Mesh.MeshSizeMin"] == [pytest.approx(0.35 * 0.9)]
    assert observed["Mesh.MeshSizeMax"] == [pytest.approx(0.35)]


def test_automatic_target_size_uses_current_surface_edges() -> None:
    source = capped_cylinder_surface(resolution=12)
    estimated = estimate_surface_target_size(source)

    result = remesh_surface(source)

    assert result.target_size == pytest.approx(estimated)


@pytest.mark.parametrize("target_size", [0.0, -1.0, float("nan")])
def test_rejects_invalid_target_size(target_size: float) -> None:
    with pytest.raises(SurfaceRemeshError, match="positive and finite"):
        remesh_surface(capped_cylinder_surface(resolution=8), target_size)


@pytest.mark.parametrize("iterations", [-1, 6, 1.5, True])
def test_rejects_invalid_smoothing_iterations(iterations: object) -> None:
    with pytest.raises(SurfaceRemeshError, match="integer from 0 to 5"):
        remesh_surface(
            capped_cylinder_surface(resolution=8),
            target_size=0.35,
            smoothing_iterations=iterations,
        )
