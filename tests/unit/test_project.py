import json
import zipfile
from pathlib import Path

import pytest

from studio.model import (
    CfdSetup,
    GeometryRevision,
    SolverOption,
)
from studio.project import (
    CfdResultReference,
    CfdResultViewState,
    ProjectFormatError,
    VolumeMeshReference,
    load_project,
    save_project,
)
from tests.helpers import capped_cylinder_surface


def _save_current_project(
    path: Path,
    *,
    cfd_setup: CfdSetup | None = None,
    volume_mesh: VolumeMeshReference | None = None,
    cfd_result: CfdResultReference | None = None,
) -> None:
    surface = capped_cylinder_surface()
    revision = GeometryRevision("geometry-0000", "Source", "source", surface)
    save_project(
        path,
        source_path=None,
        cfd_setup=cfd_setup or CfdSetup(),
        geometry_history=(revision,),
        active_geometry_revision_id=revision.revision_id,
        volume_mesh=volume_mesh,
        cfd_result=cfd_result,
    )


def test_round_trips_named_solver_options(tmp_path: Path) -> None:
    project_path = tmp_path / "solver-options.femxstudio"
    setup = CfdSetup(
        solver_backend="resolve-cuda",
        resolve_options=(
            SolverOption("solve", "gmres"),
            SolverOption("restart", "80"),
        ),
    )

    _save_current_project(project_path, cfd_setup=setup)
    restored = load_project(project_path)

    assert restored.cfd_setup.solver_backend == "resolve-cuda"
    assert restored.cfd_setup.resolve_options == setup.resolve_options


def test_rejects_noncurrent_project_format(tmp_path: Path) -> None:
    project_path = tmp_path / "old-format.femxstudio"
    replacement_path = tmp_path / "replacement.femxstudio"
    _save_current_project(project_path)
    with zipfile.ZipFile(project_path) as archive:
        contents = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(contents["manifest.json"])
    manifest["version"] = 7
    contents["manifest.json"] = json.dumps(manifest).encode("utf-8")
    with zipfile.ZipFile(
        replacement_path,
        "w",
        zipfile.ZIP_DEFLATED,
    ) as archive:
        for name, content in contents.items():
            archive.writestr(name, content)

    with pytest.raises(ProjectFormatError, match="requires version 8"):
        load_project(replacement_path)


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

    _save_current_project(
        project_path,
        volume_mesh=VolumeMeshReference(
            mesh_path,
            target_size=0.0015,
            geometry_revision_id="geometry-0000",
        ),
        cfd_result=CfdResultReference(
            job_directory,
            result_directory,
            view,
            geometry_revision_id="geometry-0000",
        ),
    )

    with zipfile.ZipFile(project_path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["version"] == 8
    assert manifest["volume_mesh"] == {
        "path": "mesh/volume.msh",
        "target_size": 0.0015,
        "geometry_revision_id": "geometry-0000",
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
        geometry_revision_id="geometry-0000",
    )
    assert restored.cfd_result == CfdResultReference(
        moved_workspace / "cfd" / "run-001",
        moved_workspace / "cfd" / "run-001" / "result",
        view,
        geometry_revision_id="geometry-0000",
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

    _save_current_project(
        project_path,
        cfd_result=CfdResultReference(
            None,
            None,
            view,
            flow_path=result_path,
            geometry_revision_id="geometry-0000",
        ),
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
        geometry_revision_id="geometry-0000",
    )


def test_round_trips_every_geometry_history_revision(tmp_path: Path) -> None:
    project_path = tmp_path / "geometry-history.femxstudio"
    source = capped_cylinder_surface(resolution=8)
    cut = capped_cylinder_surface(resolution=10)
    current = capped_cylinder_surface(resolution=12)
    history = (
        GeometryRevision("geometry-0000", "Source", "source", source),
        GeometryRevision("geometry-0001", "Plane Cut 1", "plane_cut", cut),
        GeometryRevision("geometry-0002", "Caps 1", "caps", current),
    )

    save_project(
        project_path,
        source_path=None,
        cfd_setup=CfdSetup(),
        geometry_history=history,
        active_geometry_revision_id="geometry-0002",
    )

    with zipfile.ZipFile(project_path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert "geometry_history/0000.vtp" in archive.namelist()
        assert "geometry_history/0001.vtp" in archive.namelist()
    restored = load_project(project_path)

    assert manifest["geometry_history"]["active_revision_id"] == "geometry-0002"
    assert [revision.label for revision in restored.geometry_history] == [
        "Source",
        "Plane Cut 1",
        "Caps 1",
    ]
    assert [
        revision.surface.num_triangles for revision in restored.geometry_history
    ] == [
        source.num_triangles,
        cut.num_triangles,
        current.num_triangles,
    ]
    assert restored.active_geometry_revision_id == "geometry-0002"
