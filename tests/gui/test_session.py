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
    assert undo_spy.at(1) == [False]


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

    capped = restored_session.cap_detected_openings()
    created_id = capped.created_boundary_ids[0]
    assert capped.surface.boundaries[created_id].source is BoundarySource.CUT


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
