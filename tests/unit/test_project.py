import json
import zipfile
from pathlib import Path

from studio.model import (
    BoundarySource,
    CfdBoundaryConditionKind,
    CfdSetup,
    SolverOption,
)
from studio.project import (
    CfdResultReference,
    CfdResultViewState,
    VolumeMeshReference,
    load_project,
    save_project,
)
from tests.helpers import capped_cylinder_surface


def test_loads_version_one_boundary_types_as_cfd_assignments(
    tmp_path: Path,
) -> None:
    current_path = tmp_path / "current.femxstudio"
    legacy_path = tmp_path / "legacy.femxstudio"
    save_project(current_path, capped_cylinder_surface(), None, ())

    with zipfile.ZipFile(current_path) as current:
        manifest = json.loads(current.read("manifest.json"))
        surface = current.read("surface.vtp")
    manifest["version"] = 1
    manifest.pop("cfd_setup")
    legacy_kinds = {0: "wall", 1: "inlet", 2: "outlet"}
    for boundary in manifest["boundaries"]:
        boundary["kind"] = legacy_kinds[boundary["boundary_id"]]
        if boundary["boundary_id"] == 0:
            boundary["source"] = "wall"
    with zipfile.ZipFile(legacy_path, "w", zipfile.ZIP_DEFLATED) as legacy:
        legacy.writestr("manifest.json", json.dumps(manifest))
        legacy.writestr("surface.vtp", surface)

    project = load_project(legacy_path)
    conditions = project.cfd_setup.conditions_by_id()

    assert project.surface.boundaries[0].source is BoundarySource.IMPORTED_SURFACE
    assert conditions[0].kind is CfdBoundaryConditionKind.NO_SLIP
    assert conditions[1].kind is CfdBoundaryConditionKind.VELOCITY_INLET
    assert conditions[2].kind is CfdBoundaryConditionKind.PRESSURE


def test_round_trips_named_solver_options(tmp_path: Path) -> None:
    project_path = tmp_path / "solver-options.femxstudio"
    setup = CfdSetup(
        solver_backend="resolve-cuda",
        resolve_options=(
            SolverOption("solve", "gmres"),
            SolverOption("restart", "80"),
        ),
    )

    save_project(
        project_path,
        capped_cylinder_surface(),
        None,
        (),
        setup,
    )
    restored = load_project(project_path)

    assert restored.cfd_setup.solver_backend == "resolve-cuda"
    assert restored.cfd_setup.resolve_options == setup.resolve_options


def test_round_trips_portable_external_mesh_and_cfd_result_paths(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "original"
    mesh_path = workspace / "mesh" / "volume.msh"
    job_directory = workspace / "cfd" / "run-001"
    result_directory = job_directory / "result"
    mesh_path.parent.mkdir(parents=True)
    result_directory.mkdir(parents=True)
    mesh_path.write_text("mesh", encoding="utf-8")
    project_path = workspace / "vessel.femxstudio"
    view = CfdResultViewState(
        velocity_component="z",
        fixed_color_range=True,
        color_range_minimum=-0.2,
        color_range_maximum=0.8,
        time_step_index=3,
        slice_visible=True,
        slice_axis="y",
        slice_position=0.37,
        slice_smoothing=False,
        slice_widget_visible=False,
        slice_context_visible=False,
    )

    save_project(
        project_path,
        capped_cylinder_surface(),
        None,
        (),
        volume_mesh=VolumeMeshReference(mesh_path, target_size=0.0015),
        cfd_result=CfdResultReference(job_directory, result_directory, view),
    )

    with zipfile.ZipFile(project_path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["version"] == 5
    assert manifest["volume_mesh"] == {
        "path": "mesh/volume.msh",
        "target_size": 0.0015,
    }
    assert manifest["cfd_result"]["job_directory"] == "cfd/run-001"
    assert manifest["cfd_result"]["result_directory"] == "cfd/run-001/result"
    assert manifest["cfd_result"]["source"] == "job"

    moved_workspace = tmp_path / "moved"
    workspace.rename(moved_workspace)
    restored = load_project(moved_workspace / project_path.name)

    assert restored.volume_mesh == VolumeMeshReference(
        moved_workspace / "mesh" / "volume.msh",
        target_size=0.0015,
    )
    assert restored.cfd_result == CfdResultReference(
        moved_workspace / "cfd" / "run-001",
        moved_workspace / "cfd" / "run-001" / "result",
        view,
    )


def test_round_trips_direct_xdmf_result_path(tmp_path: Path) -> None:
    workspace = tmp_path / "original"
    result_path = workspace / "cfd" / "flow.xdmf"
    result_path.parent.mkdir(parents=True)
    result_path.write_text("<Xdmf/>", encoding="utf-8")
    project_path = workspace / "vessel.femxstudio"
    view = CfdResultViewState(
        velocity_component="y",
        time_step_index=2,
        slice_visible=True,
        slice_axis="z",
        slice_position=0.6,
    )

    save_project(
        project_path,
        capped_cylinder_surface(),
        None,
        (),
        cfd_result=CfdResultReference(None, None, view, flow_path=result_path),
    )

    with zipfile.ZipFile(project_path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["cfd_result"]["source"] == "xdmf"
    assert manifest["cfd_result"]["flow_path"] == "cfd/flow.xdmf"
    assert "job_directory" not in manifest["cfd_result"]
    assert "result_directory" not in manifest["cfd_result"]

    moved_workspace = tmp_path / "moved"
    workspace.rename(moved_workspace)
    restored = load_project(moved_workspace / project_path.name)

    assert restored.cfd_result == CfdResultReference(
        None,
        None,
        view,
        flow_path=moved_workspace / "cfd" / "flow.xdmf",
    )
