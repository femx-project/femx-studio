"""Tests for the GUI-to-domain session adapter."""

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtTest import QSignalSpy
from vtk import vtkPLYWriter, vtkSTLWriter

from studio.gui import StudioSession
from studio.meshing import MeshOptions, generate_mesh
from studio.model import (
    BoundarySource,
    CfdBoundaryCondition,
    CfdBoundaryConditionKind,
    CfdSetup,
)
from studio.project import CfdResultViewState
from tests.helpers import capped_cylinder_surface, open_cylinder_surface


def _write_stl(path: Path) -> None:
    writer = vtkSTLWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(capped_cylinder_surface(resolution=12).poly_data)
    writer.SetFileTypeToBinary()
    assert writer.Write() == 1


def _write_open_stl(path: Path) -> None:
    writer = vtkSTLWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(open_cylinder_surface(resolution=12).poly_data)
    writer.SetFileTypeToBinary()
    assert writer.Write() == 1


def test_load_stl_publishes_complete_session_state(tmp_path: Path) -> None:
    path = tmp_path / "vessel.stl"
    _write_stl(path)
    session = StudioSession()
    surface_spy = QSignalSpy(session.surface_changed)
    summary_spy = QSignalSpy(session.summary_changed)
    validation_spy = QSignalSpy(session.validation_changed)

    surface = session.load_stl(path, "mm")

    assert session.source_path == path.resolve()
    assert session.surface is surface
    assert session.summary is not None
    assert session.summary.num_triangles == surface.num_triangles
    assert session.validation is not None
    assert session.validation.is_valid_for_meshing
    assert surface.length_unit == "mm"
    assert surface_spy.count() == 1
    assert summary_spy.count() == 1
    assert validation_spy.count() == 1


def test_load_surface_dispatches_ply(tmp_path: Path) -> None:
    path = tmp_path / "vessel.ply"
    writer = vtkPLYWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(capped_cylinder_surface(resolution=12).poly_data)
    writer.SetFileTypeToBinary()
    assert writer.Write() == 1
    session = StudioSession()

    surface = session.load_surface(path, "cm")

    assert session.source_path == path.resolve()
    assert session.surface is surface
    assert surface.length_unit == "cm"
    assert session.validation is not None
    assert session.validation.is_valid_for_meshing


def test_changes_length_unit_without_resetting_surface_or_cfd_setup(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    project_path = tmp_path / "vessel.femxstudio"
    _write_stl(source_path)
    session = StudioSession()
    original = session.load_surface(source_path, "mm")
    session.update_boundary(1, "vessel_wall")
    setup = CfdSetup(
        density=1030.0,
        dynamic_viscosity=0.004,
        time_step=0.002,
        end_time=0.2,
        mpi_processes=3,
        boundary_conditions=(
            CfdBoundaryCondition(1, CfdBoundaryConditionKind.NO_SLIP),
        ),
    )
    session.set_cfd_setup(setup)
    session.save_project(project_path)
    edited_boundaries = dict(session.surface.boundaries)
    points = original.points().copy()
    source_spy = QSignalSpy(session.source_changed)
    surface_spy = QSignalSpy(session.surface_changed)
    unit_spy = QSignalSpy(session.length_unit_changed)
    cfd_spy = QSignalSpy(session.cfd_setup_changed)

    changed = session.set_length_unit("m")

    assert changed is session.surface
    assert changed is not original
    assert changed.poly_data is original.poly_data
    np.testing.assert_allclose(changed.points(), points)
    assert changed.boundaries == edited_boundaries
    assert changed.length_unit == "m"
    assert session.source_path == source_path.resolve()
    assert session.project_path == project_path.resolve()
    assert session.cfd_setup == setup
    assert session.is_dirty
    assert source_spy.count() == 0
    assert surface_spy.count() == 0
    assert unit_spy.count() == 1
    assert cfd_spy.count() == 0


def test_plane_cut_undo_keeps_changed_length_unit(tmp_path: Path) -> None:
    path = tmp_path / "vessel.stl"
    _write_stl(path)
    session = StudioSession()
    session.load_surface(path, "mm")
    session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )

    session.set_length_unit("m")

    assert session.undo_plane_cut().length_unit == "m"


def test_load_surface_dispatches_gmsh_mesh_and_publishes_it(
    tmp_path: Path,
) -> None:
    path = tmp_path / "vessel.msh"
    generate_mesh(
        capped_cylinder_surface(resolution=12),
        path,
        MeshOptions(target_size=0.4),
    )
    session = StudioSession()
    mesh_spy = QSignalSpy(session.mesh_generated)

    surface = session.load_surface(path, "mm")

    assert session.surface is surface
    assert {boundary.name for boundary in surface.boundaries.values()} == {
        "wall",
        "inlet",
        "outlet",
    }
    assert mesh_spy.count() == 1
    assert mesh_spy.at(0)[0].output_path == path.resolve()


def test_project_restores_volume_mesh_target_and_cfd_result_reference(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    mesh_path = tmp_path / "mesh" / "volume.msh"
    project_path = tmp_path / "vessel.femxstudio"
    job_directory = tmp_path / "cfd" / "run-001"
    result_directory = job_directory / "result"
    mesh_path.parent.mkdir()
    result_directory.mkdir(parents=True)
    _write_stl(source_path)
    session = StudioSession()
    session.load_surface(source_path)
    generated = session.generate_volume_mesh(mesh_path, 0.4)
    view = CfdResultViewState(
        velocity_component="x",
        time_step_index=1,
        slice_visible=True,
        slice_axis="z",
        slice_position=0.25,
    )
    session.set_cfd_result(job_directory, result_directory, view)
    session.save_project(project_path)
    restored = StudioSession()
    mesh_spy = QSignalSpy(restored.mesh_generated)
    result_spy = QSignalSpy(restored.cfd_result_changed)

    restored.load_project(project_path)

    assert mesh_spy.count() == 1
    assert restored.volume_mesh_summary is not None
    assert restored.volume_mesh_summary.output_path == generated.output_path
    assert restored.volume_mesh_reference is not None
    assert restored.volume_mesh_reference.target_size == 0.4
    assert (
        restored.volume_mesh_reference.geometry_revision_id
        == restored.active_geometry_revision_id
    )
    assert result_spy.count() == 1
    assert restored.cfd_result is not None
    assert restored.cfd_result.job_directory == job_directory.resolve()
    assert restored.cfd_result.result_directory == result_directory.resolve()
    assert restored.cfd_result.view == view
    assert (
        restored.cfd_result.geometry_revision_id == restored.active_geometry_revision_id
    )
    assert not restored.is_dirty


def test_session_associates_a_direct_xdmf_result(tmp_path: Path) -> None:
    source_path = tmp_path / "vessel.stl"
    flow_path = tmp_path / "results" / "flow.xdmf"
    flow_path.parent.mkdir()
    flow_path.write_text("<Xdmf/>", encoding="utf-8")
    _write_stl(source_path)
    session = StudioSession()
    session.load_surface(source_path)
    result_spy = QSignalSpy(session.cfd_result_changed)
    view = CfdResultViewState(velocity_component="z", time_step_index=1)

    reference = session.set_cfd_flow_result(flow_path, view)

    assert reference.flow_path == flow_path.resolve()
    assert reference.job_directory is None
    assert reference.result_directory is None
    assert reference.view == view
    assert session.cfd_result == reference
    assert result_spy.count() == 1
    assert session.is_dirty


def test_project_opens_with_warning_when_saved_mesh_is_missing(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    mesh_path = tmp_path / "volume.msh"
    project_path = tmp_path / "vessel.femxstudio"
    _write_stl(source_path)
    session = StudioSession()
    session.load_surface(source_path)
    session.generate_volume_mesh(mesh_path, 0.4)
    session.save_project(project_path)
    mesh_path.unlink()
    restored = StudioSession()
    warning_spy = QSignalSpy(restored.project_resource_warning)

    surface = restored.load_project(project_path)

    assert surface.num_triangles > 0
    assert restored.volume_mesh_summary is None
    assert restored.volume_mesh_reference is not None
    assert restored.volume_mesh_reference.path == mesh_path.resolve()
    assert warning_spy.count() == 1
    assert "Saved volume mesh is unavailable" in warning_spy.at(0)[0]
    assert not restored.is_dirty


def test_load_surface_rejects_unsupported_extension(tmp_path: Path) -> None:
    session = StudioSession()

    with pytest.raises(ValueError, match=r"expected \.stl, \.ply, or \.msh"):
        session.load_surface(tmp_path / "vessel.obj")


def test_mesh_generation_requires_a_valid_surface(tmp_path: Path) -> None:
    session = StudioSession()

    with pytest.raises(RuntimeError, match="load a surface"):
        session.generate_volume_mesh(tmp_path / "vessel.msh")

    path = tmp_path / "open-vessel.stl"
    _write_open_stl(path)
    session.load_surface(path)

    with pytest.raises(RuntimeError, match="validation issues"):
        session.generate_volume_mesh(tmp_path / "vessel.msh")


def test_remeshes_surface_and_restores_it_with_undo(tmp_path: Path) -> None:
    session = StudioSession()
    with pytest.raises(RuntimeError, match="load a surface"):
        session.remesh_surface(0.35)

    path = tmp_path / "vessel.stl"
    _write_stl(path)
    original = session.load_surface(path, "mm")
    surface_spy = QSignalSpy(session.surface_changed)
    remeshed_spy = QSignalSpy(session.surface_remeshed)
    undo_spy = QSignalSpy(session.remesh_undo_available_changed)

    result = session.remesh_surface(0.35)

    assert session.surface is result.surface
    assert result.surface is not original
    assert result.output_num_triangles > result.input_num_triangles
    assert session.validation is result.validation
    assert session.validation.is_valid_for_meshing
    assert surface_spy.count() == 1
    assert remeshed_spy.count() == 1
    assert undo_spy.at(0) == [True]

    restored = session.undo_surface_remesh()

    assert restored is original
    assert session.surface is original
    assert surface_spy.count() == 2
    assert undo_spy.at(1) == [False]


def test_detects_and_caps_openings_as_one_session_transition(
    tmp_path: Path,
) -> None:
    path = tmp_path / "open-vessel.stl"
    writer = vtkSTLWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(open_cylinder_surface(resolution=12).poly_data)
    writer.SetFileTypeToBinary()
    assert writer.Write() == 1

    session = StudioSession()
    session.load_stl(path, "mm")
    openings_spy = QSignalSpy(session.openings_changed)
    surface_spy = QSignalSpy(session.surface_changed)

    openings = session.detect_openings()

    assert len(openings) == 2
    assert openings_spy.count() == 1
    assert all(opening.num_edges == 12 for opening in openings)

    result = session.cap_detected_openings()

    assert result.created_boundary_ids == (2, 3)
    assert session.surface is result.surface
    assert session.openings == ()
    assert session.validation is result.validation
    assert session.validation.is_valid_for_meshing
    assert surface_spy.count() == 1
    assert openings_spy.count() == 2

    surface_before_edit = session.surface
    updated = session.update_boundary(2, "main_inlet")

    assert updated.boundary_id == 2
    assert updated.name == "main_inlet"
    assert session.surface.poly_data is surface_before_edit.poly_data
    assert session.surface.boundaries[3].name == "boundary_3"

    with pytest.raises(ValueError, match="unique"):
        session.update_boundary(3, "main_inlet")

    assert session.surface.boundaries[3].name == "boundary_3"


def test_applies_caps_and_undoes_plane_cut(tmp_path: Path) -> None:
    path = tmp_path / "vessel.stl"
    _write_stl(path)
    session = StudioSession()
    original = session.load_surface(path, "mm")
    surface_spy = QSignalSpy(session.surface_changed)
    undo_spy = QSignalSpy(session.cut_undo_available_changed)

    cut = session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )

    assert session.surface is cut.surface
    assert session.validation is cut.validation
    assert not session.validation.is_valid_for_meshing
    assert surface_spy.count() == 1
    assert undo_spy.at(0) == [True]

    openings = session.detect_openings()
    capped = session.cap_detected_openings()

    assert len(openings) == 1
    assert capped.validation.is_valid_for_meshing
    created = capped.created_boundary_ids[0]
    assert capped.surface.boundaries[created].source is BoundarySource.CUT

    restored = session.undo_plane_cut()

    assert restored is original
    assert session.surface is original
    assert session.validation.is_valid_for_meshing
    assert surface_spy.count() == 3
    assert undo_spy.at(undo_spy.count() - 1) == [False]


def test_undoes_multiple_plane_cuts_in_reverse_order(tmp_path: Path) -> None:
    path = tmp_path / "vessel.stl"
    _write_stl(path)
    session = StudioSession()
    original = session.load_surface(path, "mm")
    undo_spy = QSignalSpy(session.cut_undo_available_changed)

    first_cut = session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    ).surface
    second_cut = session.apply_plane_cut(
        origin=(0.0, 0.0, 1.5),
        normal=(0.0, 0.0, 1.0),
    ).surface

    assert session.surface is second_cut
    assert undo_spy.at(0) == [True]
    assert undo_spy.at(1) == [True]

    assert session.undo_plane_cut() is first_cut
    assert session.surface is first_cut
    assert undo_spy.at(2) == [True]

    assert session.undo_plane_cut() is original
    assert session.surface is original
    assert undo_spy.at(3) == [False]

    with pytest.raises(RuntimeError, match="no plane cut"):
        session.undo_plane_cut()


def test_saves_and_restores_an_edited_project_without_the_source_file(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    project_path = tmp_path / "vessel.femxstudio"
    _write_stl(source_path)
    session = StudioSession()
    session.load_surface(source_path, "cm")
    source_points = session.surface.points().copy()
    source_boundaries = dict(session.surface.boundaries)
    cut = session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    session.update_boundary(1, "vessel_wall")
    cfd_setup = CfdSetup(
        density=1000.0,
        mpi_processes=4,
        boundary_conditions=(
            CfdBoundaryCondition(1, CfdBoundaryConditionKind.NO_SLIP),
        ),
    )
    session.set_cfd_setup(cfd_setup)
    saved_points = cut.surface.points().copy()
    dirty_spy = QSignalSpy(session.dirty_changed)

    saved_path = session.save_project(project_path)

    assert saved_path == project_path.resolve()
    assert session.project_path == project_path.resolve()
    assert not session.is_dirty
    assert dirty_spy.at(0) == [False]

    source_path.unlink()
    restored_session = StudioSession()
    restored = restored_session.load_project(project_path)

    assert restored_session.project_path == project_path.resolve()
    assert restored_session.source_path == source_path.resolve()
    assert not restored_session.is_dirty
    assert restored.length_unit == "cm"
    assert restored.boundaries[1].name == "vessel_wall"
    assert restored_session.cfd_setup == cfd_setup
    np.testing.assert_allclose(restored.points(), saved_points)
    assert len(restored_session.openings) == 1
    assert restored_session.source_surface is not None
    np.testing.assert_allclose(
        restored_session.source_surface.points(),
        source_points,
    )
    assert restored_session.source_surface.boundaries == source_boundaries
    assert restored_session.can_revert_to_source

    capped = restored_session.cap_detected_openings()
    created_id = capped.created_boundary_ids[0]
    assert capped.surface.boundaries[created_id].source is BoundarySource.CUT

    reverted = restored_session.revert_to_source()

    np.testing.assert_allclose(reverted.points(), source_points)
    assert reverted.boundaries == source_boundaries
    assert restored_session.surface_is_source
    assert not restored_session.can_revert_to_source
    assert restored_session.is_dirty


def test_switching_history_hides_and_restores_revision_resources(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    mesh_path = tmp_path / "volume.msh"
    _write_stl(source_path)
    session = StudioSession()
    source = session.load_surface(source_path)
    session.generate_volume_mesh(mesh_path, 0.4)
    session.set_cfd_result(tmp_path / "run", tmp_path / "run" / "result")
    cfd_result = session.cfd_result
    result_spy = QSignalSpy(session.cfd_result_changed)
    session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    assert session.volume_mesh_summary is None
    assert result_spy.at(0) == [None]

    reverted = session.revert_to_source()

    assert reverted is source
    assert session.volume_mesh_reference is not None
    assert session.cfd_result is cfd_result
    assert session.cfd_setup == CfdSetup().for_boundary_ids(source.boundaries)
    assert session.volume_mesh_summary is not None
    assert result_spy.at(result_spy.count() - 1) == [cfd_result]


def test_saves_reopens_and_activates_intermediate_geometry_history(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    project_path = tmp_path / "history.femxstudio"
    _write_stl(source_path)
    session = StudioSession()
    session.load_surface(source_path)
    cut = session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    ).surface
    session.detect_openings()
    capped = session.cap_detected_openings().surface
    session.save_project(project_path)

    restored = StudioSession()
    assert restored.load_project(project_path).num_triangles == capped.num_triangles
    assert [revision.label for revision in restored.geometry_history] == [
        "Source",
        "Plane Cut 1",
        "Caps 1",
    ]

    intermediate = restored.activate_geometry_revision("geometry-0001")

    assert intermediate.num_triangles == cut.num_triangles
    np.testing.assert_allclose(intermediate.points(), cut.points())
    assert len(restored.geometry_history) == 3


def test_processing_from_older_geometry_replaces_only_later_history(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    _write_stl(source_path)
    session = StudioSession()
    session.load_surface(source_path)
    session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    session.detect_openings()
    session.cap_detected_openings()
    removed_revision_id = session.geometry_history[-1].revision_id
    session.activate_geometry_revision("geometry-0001")

    session.cap_detected_openings()

    assert len(session.geometry_history) == 3
    assert removed_revision_id not in {
        revision.revision_id for revision in session.geometry_history
    }
    assert session.geometry_history[-1].label == "Caps 1"
    assert session.geometry_history[-1].revision_id == "geometry-0003"


def test_deleting_geometry_revision_removes_following_history_and_resources(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    mesh_path = tmp_path / "mesh" / "volume.msh"
    project_path = tmp_path / "trimmed.femxstudio"
    run_directory = tmp_path / "run"
    result_directory = run_directory / "result"
    _write_stl(source_path)
    result_directory.mkdir(parents=True)
    result_marker = result_directory / "keep.txt"
    result_marker.write_text("external CFD data")
    session = StudioSession()
    session.load_surface(source_path)
    session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    session.detect_openings()
    session.cap_detected_openings()
    session.generate_volume_mesh(mesh_path, 0.4)
    session.set_cfd_result(run_directory, result_directory)
    session.apply_plane_cut(
        origin=(0.0, 0.0, 1.5),
        normal=(0.0, 0.0, 1.0),
    )

    assert session.geometry_revision_deletion_summary("geometry-0002") == (
        2,
        True,
        True,
    )
    removed = session.delete_geometry_revision("geometry-0002")

    assert removed == ("geometry-0002", "geometry-0003")
    assert tuple(revision.revision_id for revision in session.geometry_history) == (
        "geometry-0000",
        "geometry-0001",
    )
    assert session.active_geometry_revision_id == "geometry-0001"
    assert session.volume_mesh_reference is None
    assert session.volume_mesh_summary is None
    assert session.cfd_result is None
    assert mesh_path.exists()
    assert result_marker.read_text() == "external CFD data"
    assert session.is_dirty

    session.save_project(project_path)
    restored = StudioSession()
    restored.load_project(project_path)

    assert tuple(revision.revision_id for revision in restored.geometry_history) == (
        "geometry-0000",
        "geometry-0001",
    )
    assert restored.active_geometry_revision_id == "geometry-0001"
    assert restored.volume_mesh_reference is None
    assert restored.cfd_result is None


def test_deleting_source_clears_session_without_deleting_external_files(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    mesh_path = tmp_path / "mesh" / "volume.msh"
    run_directory = tmp_path / "run"
    result_directory = run_directory / "result"
    _write_stl(source_path)
    result_directory.mkdir(parents=True)
    result_marker = result_directory / "keep.txt"
    result_marker.write_text("external CFD data")
    session = StudioSession()
    session.load_surface(source_path)
    session.generate_volume_mesh(mesh_path, 0.4)
    session.set_cfd_result(run_directory, result_directory)
    session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    cleared_spy = QSignalSpy(session.session_cleared)

    assert session.geometry_revision_deletion_summary("geometry-0000") == (
        2,
        True,
        True,
    )
    removed = session.delete_geometry_revision("geometry-0000")

    assert removed == ("geometry-0000", "geometry-0001")
    assert session.source_path is None
    assert session.project_path is None
    assert session.surface is None
    assert session.source_surface is None
    assert session.geometry_history == ()
    assert session.active_geometry_revision_id is None
    assert session.summary is None
    assert session.validation is None
    assert session.volume_mesh_reference is None
    assert session.cfd_result is None
    assert session.cfd_setup == CfdSetup()
    assert cleared_spy.count() == 1
    assert not session.is_dirty
    assert source_path.exists()
    assert mesh_path.exists()
    assert result_marker.read_text() == "external CFD data"


def test_project_save_records_undetected_original_openings(tmp_path: Path) -> None:
    source_path = tmp_path / "open-vessel.stl"
    project_path = tmp_path / "open-vessel.femxstudio"
    _write_open_stl(source_path)
    session = StudioSession()
    session.load_surface(source_path)

    session.save_project(project_path)
    restored_session = StudioSession()
    restored_session.load_project(project_path)

    assert len(restored_session.openings) == 2
    capped = restored_session.cap_detected_openings()
    assert all(
        capped.surface.boundaries[boundary_id].source is BoundarySource.ORIGINAL_OPENING
        for boundary_id in capped.created_boundary_ids
    )


def test_preserves_original_opening_source_across_plane_cut(
    tmp_path: Path,
) -> None:
    path = tmp_path / "open-vessel.stl"
    _write_open_stl(path)
    session = StudioSession()
    session.load_surface(path, "mm")

    session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    result = session.cap_detected_openings()

    sources = [
        result.surface.boundaries[boundary_id].source
        for boundary_id in result.created_boundary_ids
    ]
    assert sources.count(BoundarySource.ORIGINAL_OPENING) == 1
    assert sources.count(BoundarySource.CUT) == 1
