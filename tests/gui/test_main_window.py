"""Main-window wiring and labeled-surface display tests."""

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QKeySequence, QPalette
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFileIconProvider,
    QListView,
    QMessageBox,
    QToolBar,
    QToolButton,
    QTreeView,
)
from vtk import vtkCutter, vtkPLYWriter, vtkSTLWriter
from vtkmodules.vtkCommonCore import reference

from studio.gui import MainWindow, StudioSession, VtkSurfaceView
from studio.gui.main_window import _configure_file_dialog
from studio.gui.panels import BoundaryPanel
from studio.gui.theme import StudioTheme, apply_theme, viewer_colors_for
from studio.meshing import MeshOptions, generate_mesh
from studio.model import (
    BoundarySource,
    CfdBoundaryCondition,
    CfdBoundaryConditionKind,
    CfdSetup,
)
from studio.project import CfdResultViewState
from tests.helpers import capped_cylinder_surface, open_cylinder_surface


def _write_stl(path: Path, *, x_offset: float = 0.0) -> None:
    surface = capped_cylinder_surface(resolution=12)
    if x_offset:
        points = surface.poly_data.GetPoints()
        for point_id in range(points.GetNumberOfPoints()):
            x, y, z = points.GetPoint(point_id)
            points.SetPoint(point_id, x + x_offset, y, z)
        points.Modified()
    writer = vtkSTLWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(surface.poly_data)
    writer.SetFileTypeToASCII()
    assert writer.Write() == 1


def _write_valid_cfd_result(result_directory: Path) -> None:
    result_directory.mkdir(parents=True)
    grids = []
    for index, (time, speed) in enumerate(((0.0, 1.0), (0.25, 2.0))):
        velocity = " ".join(f"{speed} 0 0" for _ in range(4))
        grids.append(
            f"""
            <Grid Name="Step{index}" GridType="Uniform">
              <Time Value="{time}"/>
              <Topology TopologyType="Tetrahedron" NumberOfElements="1">
                <DataItem Dimensions="1 4" NumberType="Int" Format="XML">
                  0 1 2 3
                </DataItem>
              </Topology>
              <Geometry GeometryType="XYZ">
                <DataItem Dimensions="4 3" NumberType="Float" Format="XML">
                  0 0 0  1 0 0  0 1 0  0 0 1
                </DataItem>
              </Geometry>
              <Attribute Name="velocity" AttributeType="Vector" Center="Node">
                <DataItem Dimensions="4 3" NumberType="Float" Format="XML">
                  {velocity}
                </DataItem>
              </Attribute>
            </Grid>
            """
        )
    (result_directory / "flow.xdmf").write_text(
        """
        <?xml version="1.0"?>
        <Xdmf Version="2.0">
          <Domain>
            <Grid Name="time_series" GridType="Collection" CollectionType="Temporal">
        """.lstrip()
        + "".join(grids)
        + """
            </Grid>
          </Domain>
        </Xdmf>
        """,
        encoding="utf-8",
    )
    (result_directory / "flow.h5").write_text("unused", encoding="utf-8")
    (result_directory / "case.yaml").write_text("case", encoding="utf-8")
    (result_directory / "status.json").write_text(
        json.dumps(
            {
                "format": "femx-cfd-forward-status",
                "version": 1,
                "state": "complete",
            }
        ),
        encoding="utf-8",
    )
    (result_directory / "result.json").write_text(
        json.dumps(
            {
                "format": "femx-cfd-forward-result",
                "version": 1,
                "flow": "flow.xdmf",
                "data": "flow.h5",
                "case": "case.yaml",
            }
        ),
        encoding="utf-8",
    )


def test_main_window_loads_stl_and_updates_workflow_panels(
    qtbot, tmp_path: Path
) -> None:
    path = tmp_path / "vessel.stl"
    _write_stl(path)
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.import_panel.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    assert window.import_panel.coordinate_unit_label.text() == "Coordinates"
    assert window.import_panel.unit_combo.currentText() == "m"
    assert "no reliable built-in length unit" in (
        window.import_panel.unit_combo.toolTip()
    )
    assert window.import_panel.browse_button.minimumWidth() == (
        window.import_panel.import_button.minimumWidth()
    )
    pointer_screen = QGuiApplication.screenAt(QCursor.pos())
    available = (pointer_screen or window.screen()).availableGeometry()
    assert window.width() <= available.width()
    assert window.height() <= available.height()
    assert available.contains(window.geometry().center())
    assert not window.fit_action.isEnabled()
    assert window.load_surface(str(path), "cm")

    assert window.vtk_view.surface is window.session.surface
    assert window.fit_action.isEnabled()
    assert window.import_panel.path_edit.text() == str(path.resolve())
    assert window.import_panel.triangles_value.text() != "—"
    assert window.import_panel.dimensions_value.text().endswith(" cm")
    assert window.validation_panel.status_value.text() == "Ready for volume meshing"
    assert window.meshing_panel.output_path == str(path.with_suffix(".msh"))
    assert window.meshing_panel.target_size_spin.suffix() == " cm"
    assert window.meshing_panel.generate_button.isEnabled()
    assert window.project_root_item.text(0) == "vessel"
    source_item = window._geometry_tree_items["geometry-0000"]
    assert source_item.text(0) == "Source [Active]"
    assert source_item.checkState(0) == Qt.CheckState.Checked
    assert window.vtk_view.actor.GetVisibility()
    assert window.vtk_view.geometry_comparison_actors == {}
    assert [
        window.boundaries_item.child(index).text(0)
        for index in range(window.boundaries_item.childCount())
    ] == ["boundary_1"]
    assert "Loaded vessel.stl" in window.activity_log.toPlainText()


def test_main_window_imports_multiple_surfaces_as_independent_workspaces(
    qtbot,
    tmp_path: Path,
) -> None:
    first_path = tmp_path / "first.stl"
    second_path = tmp_path / "second.stl"
    _write_stl(first_path)
    _write_stl(second_path)
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.load_surfaces([str(first_path), str(second_path)], "mm") == 2

    assert window.project_tree.topLevelItemCount() == 2
    first_workspace, second_workspace = window._workspaces
    assert first_workspace.root_item.text(0) == "first"
    assert second_workspace.root_item.text(0) == "second"
    assert first_workspace.session.source_path == first_path.resolve()
    assert second_workspace.session.source_path == second_path.resolve()
    assert window.session is second_workspace.session
    assert window.vtk_view.surface is second_workspace.session.surface

    window.project_tree.setCurrentItem(first_workspace.geometry_item)

    assert window.session is first_workspace.session
    assert window.project_root_item is first_workspace.root_item
    assert window.vtk_view.surface is first_workspace.session.surface
    assert window.import_panel.path_edit.text() == str(first_path.resolve())

    assert window.update_boundary(1, "first_wall")
    window.project_tree.setCurrentItem(second_workspace.geometry_item)
    assert window.session is second_workspace.session
    assert window.session.surface is not None
    assert window.session.surface.boundaries[1].name == "boundary_1"


def test_selected_workspaces_are_overlaid_with_adjustable_opacity(
    qtbot,
    tmp_path: Path,
) -> None:
    first_path = tmp_path / "first.stl"
    second_path = tmp_path / "second.stl"
    _write_stl(first_path)
    _write_stl(second_path, x_offset=4.0)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surfaces([str(first_path), str(second_path)]) == 2
    first_workspace, second_workspace = window._workspaces
    assert (
        window.project_tree.selectionMode()
        == QAbstractItemView.SelectionMode.ExtendedSelection
    )

    first_revision_id = first_workspace.session.active_geometry_revision_id
    second_revision_id = second_workspace.session.active_geometry_revision_id
    assert first_revision_id is not None
    assert second_revision_id is not None
    first_layer_id = f"{first_workspace.workspace_id}:{first_revision_id}"
    second_layer_id = f"{second_workspace.workspace_id}:{second_revision_id}"

    assert tuple(window.vtk_view.workspace_overlay_actors) == (first_layer_id,)
    overlay = window.vtk_view.workspace_overlay_actors[first_layer_id]
    assert overlay.GetVisibility()
    assert overlay.GetBounds() == pytest.approx((-1.0, 1.0, -1.0, 1.0, 0.0, 2.0))
    assert window.vtk_view.actor.GetBounds() == pytest.approx(
        (3.0, 5.0, -1.0, 1.0, 0.0, 2.0)
    )

    first_item = first_workspace.geometry_tree_items[first_revision_id]
    first_item.setCheckState(0, Qt.CheckState.Unchecked)
    assert window.vtk_view.workspace_overlay_actors == {}
    first_item.setCheckState(0, Qt.CheckState.Checked)
    assert tuple(window.vtk_view.workspace_overlay_actors) == (first_layer_id,)

    first_workspace.root_item.setSelected(True)

    assert window._selected_workspaces() == (first_workspace, second_workspace)
    assert tuple(window.vtk_view.workspace_overlay_actors) == (first_layer_id,)
    overlay = window.vtk_view.workspace_overlay_actors[first_layer_id]
    assert overlay.GetVisibility()
    assert overlay.GetProperty().GetOpacity() == pytest.approx(1.0)

    window.mesh_display_panel.surface_opacity_spin.setValue(35)

    assert first_workspace.surface_opacity == pytest.approx(0.35)
    assert second_workspace.surface_opacity == pytest.approx(0.35)
    overlay = window.vtk_view.workspace_overlay_actors[first_layer_id]
    assert overlay.GetProperty().GetOpacity() == pytest.approx(0.35)
    assert window.vtk_view.actor.GetProperty().GetOpacity() == pytest.approx(0.35)
    assert window.mesh_display_panel.surface_opacity_spin.value() == 35

    first_workspace.root_item.setSelected(False)
    assert tuple(window.vtk_view.workspace_overlay_actors) == (first_layer_id,)

    window.project_tree.setCurrentItem(first_workspace.geometry_item)
    assert tuple(window.vtk_view.workspace_overlay_actors) == (second_layer_id,)
    window.mesh_display_panel.surface_opacity_spin.setValue(65)
    assert first_workspace.surface_opacity == pytest.approx(0.65)
    assert second_workspace.surface_opacity == pytest.approx(0.35)
    window.project_tree.setCurrentItem(second_workspace.geometry_item)
    assert window.mesh_display_panel.surface_opacity_spin.value() == 35
    assert window.vtk_view.actor.GetProperty().GetOpacity() == pytest.approx(0.35)


def test_failed_additional_import_keeps_existing_workspace(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_path = tmp_path / "vessel.stl"
    _write_stl(source_path)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(source_path))
    original_session = window.session
    monkeypatch.setattr(QMessageBox, "critical", lambda *_args, **_kwargs: None)

    assert not window.load_surface(str(tmp_path / "missing.stl"))

    assert window.project_tree.topLevelItemCount() == 1
    assert window.session is original_session
    assert window.session.surface is not None
    assert window.project_root_item.text(0) == "vessel"


def test_workspace_can_be_closed_without_affecting_other_geometry(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    first_path = tmp_path / "first.stl"
    second_path = tmp_path / "second.stl"
    _write_stl(first_path)
    _write_stl(second_path)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surfaces([str(first_path), str(second_path)]) == 2
    first_workspace, second_workspace = window._workspaces
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Discard,
    )

    assert window.close_workspace(first_workspace)

    assert window.project_tree.topLevelItemCount() == 1
    assert window.project_tree.topLevelItem(0) is second_workspace.root_item
    assert window.session is second_workspace.session
    assert window.session.surface is not None
    assert window.session.source_path == second_path.resolve()


def test_workspace_switch_restores_its_cfd_result(
    qtbot,
    tmp_path: Path,
) -> None:
    first_path = tmp_path / "first.stl"
    second_path = tmp_path / "second.stl"
    result_directory = tmp_path / "results"
    _write_stl(first_path)
    _write_stl(second_path)
    _write_valid_cfd_result(result_directory)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(first_path))
    first_workspace = window._active_workspace
    assert first_workspace is not None
    assert window.open_cfd_flow_result(result_directory / "flow.xdmf")
    assert window.vtk_view.flow_data is not None
    assert window.cfd_result_item is not None
    window.cfd_result_item.setCheckState(0, Qt.CheckState.Unchecked)
    assert not window.vtk_view.flow_actor.GetVisibility()
    assert window.load_surface(str(second_path))
    assert window.vtk_view.flow_data is None

    window.project_tree.setCurrentItem(first_workspace.geometry_item)

    assert window.session is first_workspace.session
    assert window.vtk_view.flow_data is not None
    assert window.cfd_flow_series is not None
    assert window.cfd_result_item is not None
    assert window.cfd_result_item.text(0) == "flow.xdmf"
    assert window.cfd_result_item.checkState(0) == Qt.CheckState.Unchecked
    assert not window.vtk_view.flow_actor.GetVisibility()


def test_properties_fit_initial_width_and_scroll_after_user_narrows(
    qtbot,
) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.properties_pane.width() >= 300)
    initial_width = window.properties_pane.width()

    property_items = (
        window.geometry_item,
        window.surface_mesh_item,
        window.boundaries_item,
        window.volume_mesh_item,
        window.cfd_setup_item,
        window.cfd_boundaries_item,
        window.cfd_solver_item,
        window.cfd_run_item,
        window.cfd_results_item,
    )
    for item in property_items:
        window.project_tree.setCurrentItem(item)
        scroll_area = window.properties_stack.currentWidget()
        assert scroll_area.horizontalScrollBar().maximum() == 0

    window.main_splitter.setSizes((180, 782, 190))
    qtbot.waitUntil(lambda: window.properties_pane.width() <= 200)

    assert window.properties_pane.width() < initial_width
    assert window.cfd_scroll_area.horizontalScrollBar().maximum() > 0


def test_main_window_loads_ply(qtbot, tmp_path: Path) -> None:
    path = tmp_path / "vessel.ply"
    writer = vtkPLYWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(capped_cylinder_surface(resolution=12).poly_data)
    writer.SetFileTypeToASCII()
    assert writer.Write() == 1
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.open_action.text() == "Open Mesh…"
    assert window.open_cfd_result_action.text() == "Open CFD Result…"
    assert [
        action.text()
        for action in window.file_menu.actions()
        if not action.isSeparator()
    ][:3] == ["Open Mesh…", "Open CFD Result…", "Open Project…"]
    assert (
        window.import_panel.path_edit.placeholderText()
        == "Select an STL, PLY, or Gmsh MSH file"
    )
    assert window.load_surface(str(path), "mm")

    assert window.vtk_view.surface is window.session.surface
    assert window.import_panel.path_edit.text() == str(path.resolve())
    assert window.validation_panel.status_value.text() == "Ready for volume meshing"


def test_main_window_loads_gmsh_tags_and_volume_mesh(qtbot, tmp_path: Path) -> None:
    path = tmp_path / "vessel.msh"
    generate_mesh(
        capped_cylinder_surface(resolution=12),
        path,
        MeshOptions(target_size=0.4),
    )
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.load_surface(str(path), "mm")

    assert window.cfd_panel.mesh_summary is not None
    assert window.cfd_panel.mesh_summary.output_path == path.resolve()
    assert [
        boundary.name for boundary in window.session.surface.boundaries.values()
    ] == ["wall", "inlet", "outlet"]
    assert window.volume_mesh_output_item is not None
    assert window.volume_mesh_output_item.text(0) == "vessel.msh"
    for boundary_id, kind in (
        (1, CfdBoundaryConditionKind.VELOCITY_INLET),
        (2, CfdBoundaryConditionKind.VELOCITY_INLET),
        (3, CfdBoundaryConditionKind.PRESSURE),
    ):
        combo = window.cfd_panel._condition_widgets[boundary_id][0]
        combo.setCurrentIndex(combo.findData(kind.value))
    window.cfd_panel._condition_widgets[2][1].setValue(0.2)
    assert "ready" in window.cfd_panel.status_value.text().lower()
    assert window.cfd_panel.run_button.isEnabled()


def test_main_window_changes_unit_without_reloading_or_resetting_cfd(
    qtbot,
    tmp_path: Path,
) -> None:
    path = tmp_path / "vessel.msh"
    generate_mesh(
        capped_cylinder_surface(resolution=12),
        path,
        MeshOptions(target_size=0.4),
    )
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(path), "mm")
    original = window.session.surface
    mesh = window.cfd_panel.mesh_summary
    mesh_item = window.volume_mesh_output_item
    setup = CfdSetup(
        density=1030.0,
        dynamic_viscosity=0.004,
        time_step=0.002,
        end_time=0.2,
        mpi_processes=2,
        boundary_conditions=(
            CfdBoundaryCondition(1, CfdBoundaryConditionKind.PRESSURE),
            CfdBoundaryCondition(
                2,
                CfdBoundaryConditionKind.VELOCITY_INLET,
                value=0.25,
            ),
            CfdBoundaryCondition(3, CfdBoundaryConditionKind.PRESSURE),
        ),
    )
    window.cfd_panel.set_setup(setup)
    window.session.set_cfd_setup(setup)
    panel_setup = window.cfd_panel.setup
    source_spy = QSignalSpy(window.session.source_changed)

    window.import_panel.unit_combo.setCurrentText("m")

    assert window.session.surface is not original
    assert window.session.surface.poly_data is original.poly_data
    assert window.session.surface.length_unit == "m"
    assert window.session.cfd_setup == setup
    assert window.cfd_panel.setup == panel_setup
    assert window.cfd_panel.mesh_summary is mesh
    assert window.volume_mesh_output_item is mesh_item
    assert window.meshing_panel.target_size_spin.suffix() == " m"
    assert window.cfd_panel.hydraulic_diameter_value.text().endswith(" m")
    assert source_spy.count() == 0

    window.import_panel.import_button.click()

    assert window.session.surface.length_unit == "m"
    assert window.session.cfd_setup == setup
    assert window.cfd_panel.mesh_summary is mesh
    assert source_spy.count() == 0


def test_main_window_saves_and_reopens_an_edited_project(qtbot, tmp_path: Path) -> None:
    source_path = tmp_path / "vessel.stl"
    project_path = tmp_path / "case.femxstudio"
    _write_stl(source_path)
    window = MainWindow()
    qtbot.addWidget(window)

    assert not window.save_project_action.isEnabled()
    assert not window.save_project_as_action.isEnabled()
    assert window.load_surface(str(source_path), "mm")
    assert window.save_project_action.isEnabled()
    assert window.save_project_as_action.isEnabled()
    assert window.windowTitle() == "vessel.stl* — femx-studio"
    assert window.update_boundary(1, "vessel_wall")
    assert window.save_project(project_path)

    assert project_path.is_file()
    assert window.windowTitle() == "case.femxstudio — femx-studio"
    assert window.project_root_item.text(0) == "case"
    assert not window.session.is_dirty

    source_path.unlink()
    restored_window = MainWindow()
    qtbot.addWidget(restored_window)
    assert restored_window.open_project(project_path)

    assert restored_window.windowTitle() == "case.femxstudio — femx-studio"
    assert restored_window.project_root_item.text(0) == "case"
    assert restored_window.session.surface is not None
    assert restored_window.session.surface.boundaries[1].name == "vessel_wall"
    assert restored_window.save_project_action.isEnabled()
    assert not restored_window.session.is_dirty


def test_main_window_compares_and_activates_geometry_history_entry(
    qtbot,
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    _write_stl(source_path)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(source_path), "m")
    source = window.session.geometry_revision("geometry-0000").surface

    window.session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )

    source_item = window._geometry_tree_items["geometry-0000"]
    cut_item = window._geometry_tree_items["geometry-0001"]
    window.project_tree.setCurrentItem(source_item)
    assert window.import_panel.activate_button.isEnabled()
    source_item.setCheckState(0, Qt.CheckState.Checked)
    comparison_actor = window.vtk_view.geometry_comparison_actors["geometry-0000"]
    comparison_mapper = window.vtk_view.geometry_comparison_mappers["geometry-0000"]
    assert comparison_actor.GetVisibility()
    assert comparison_actor.GetProperty().GetOpacity() == pytest.approx(1.0)
    assert not comparison_mapper.GetScalarVisibility()
    assert not comparison_mapper.GetInput().GetCellData().GetArray("boundary_color")
    assert comparison_actor.GetProperty().GetColor() == pytest.approx(
        source.boundaries[1].color
    )
    window.vtk_view.set_mesh_edges_visible(True)
    window.vtk_view.set_mesh_edge_width(0.4)
    window.vtk_view.set_mesh_edge_opacity(0.35)
    assert comparison_actor.GetProperty().GetEdgeVisibility()
    assert comparison_actor.GetProperty().GetLineWidth() == pytest.approx(0.4)
    assert comparison_actor.GetProperty().GetEdgeOpacity() == pytest.approx(0.35)
    cut_item.setCheckState(0, Qt.CheckState.Unchecked)
    assert not window.vtk_view.actor.GetVisibility()

    window.import_panel.activate_button.click()

    assert window.session.surface is source
    assert window.session.active_geometry_revision_id == "geometry-0000"
    assert len(window.session.geometry_history) == 2
    assert not window.import_panel.activate_button.isEnabled()
    assert window._geometry_tree_items["geometry-0000"].text(0) == "Source [Active]"
    assert window.vtk_view.actor.GetVisibility()
    assert not window.vtk_view.geometry_comparison_actors[
        "geometry-0001"
    ].GetVisibility()


def test_geometry_history_visibility_shows_only_matching_cut_openings(
    qtbot,
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    _write_stl(source_path)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(source_path), "m")

    window.session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    window.session.apply_plane_cut(
        origin=(0.0, 0.0, 1.5),
        normal=(0.0, 0.0, 1.0),
    )

    first_cut_item = window._geometry_tree_items["geometry-0001"]
    second_cut_item = window._geometry_tree_items["geometry-0002"]
    first_cut_item.setCheckState(0, Qt.CheckState.Checked)
    second_cut_item.setCheckState(0, Qt.CheckState.Unchecked)

    first_cut_openings = window.vtk_view.geometry_comparison_opening_actors[
        "geometry-0001"
    ]
    first_cut_overlay = window.vtk_view.geometry_comparison_opening_mappers[
        "geometry-0001"
    ].GetInput()
    assert first_cut_openings.GetVisibility()
    assert first_cut_overlay.GetNumberOfLines() == 1
    assert first_cut_overlay.GetCell(0).GetBounds()[4:] == pytest.approx((1.0, 1.0))
    assert not window.vtk_view.actor.GetVisibility()
    assert not window.vtk_view.openings_actor.GetVisibility()

    second_cut_item.setCheckState(0, Qt.CheckState.Checked)
    assert window.vtk_view.actor.GetVisibility()
    assert window.vtk_view.openings_actor.GetVisibility()


def test_main_window_confirms_before_replacing_later_geometry_history(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_path = tmp_path / "vessel.stl"
    _write_stl(source_path)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(source_path), "m")
    window.session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    window.session.cap_detected_openings()
    window.session.activate_geometry_revision("geometry-0001")
    original_ids = tuple(
        revision.revision_id for revision in window.session.geometry_history
    )
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Cancel,
    )

    assert not window.cap_openings()
    assert (
        tuple(revision.revision_id for revision in window.session.geometry_history)
        == original_ids
    )

    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )
    assert window.cap_openings()
    assert tuple(
        revision.revision_id for revision in window.session.geometry_history
    ) == ("geometry-0000", "geometry-0001", "geometry-0003")


def test_geometry_context_menu_offers_activation_and_cascade_delete(
    qtbot,
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    _write_stl(source_path)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(source_path), "m")
    window.session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    source_item = window._geometry_tree_items["geometry-0000"]
    window.project_tree.setCurrentItem(source_item)
    menu = window._build_geometry_context_menu("geometry-0000")
    actions = [(action.text(), action.isEnabled()) for action in menu.actions()]

    assert (
        window.project_tree.contextMenuPolicy()
        == Qt.ContextMenuPolicy.CustomContextMenu
    )
    assert actions == [("Set as Active", True), ("Delete…", True)]


def test_geometry_delete_warning_cascades_but_keeps_external_files(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_path = tmp_path / "vessel.stl"
    mesh_path = tmp_path / "mesh" / "volume.msh"
    run_directory = tmp_path / "run"
    result_directory = run_directory / "result"
    _write_stl(source_path)
    result_directory.mkdir(parents=True)
    result_marker = result_directory / "keep.txt"
    result_marker.write_text("external CFD data")
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(source_path), "m")
    window.session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    window.session.detect_openings()
    window.session.cap_detected_openings()
    window.session.generate_volume_mesh(mesh_path, 0.4)
    window.session.set_cfd_result(run_directory, result_directory)
    warnings: list[tuple[str, str]] = []
    responses = iter(
        (QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Yes)
    )

    def confirm(_parent, title, text, *_args):
        warnings.append((title, text))
        return next(responses)

    monkeypatch.setattr(QMessageBox, "warning", confirm)
    assert not window._delete_geometry_revision("geometry-0002")
    assert len(window.session.geometry_history) == 3
    assert window.session.volume_mesh_reference is not None
    assert window.session.cfd_result is not None
    assert window._delete_geometry_revision("geometry-0002")

    assert warnings[0][0] == "Delete Geometry and dependent data"
    assert "- 1 Geometry entry" in warnings[0][1]
    assert "- Volume mesh" in warnings[0][1]
    assert "- CFD result" in warnings[0][1]
    assert "will not be deleted" in warnings[0][1]
    assert tuple(window._geometry_tree_items) == (
        "geometry-0000",
        "geometry-0001",
    )
    assert window.session.active_geometry_revision_id == "geometry-0001"
    assert window.session.volume_mesh_reference is None
    assert window.session.cfd_result is None
    assert mesh_path.exists()
    assert result_marker.read_text() == "external CFD data"


def test_deleting_source_restores_empty_main_window(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_path = tmp_path / "vessel.stl"
    _write_stl(source_path)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(source_path), "m")
    window.session.apply_plane_cut(
        origin=(0.0, 0.0, 1.0),
        normal=(0.0, 0.0, 1.0),
    )
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )

    assert window._delete_geometry_revision("geometry-0000")

    assert window.session.surface is None
    assert window.session.geometry_history == ()
    assert window.project_root_item.text(0) == "Untitled"
    assert [
        window.geometry_item.child(index).text(0)
        for index in range(window.geometry_item.childCount())
    ] == ["No geometry loaded"]
    assert window.vtk_view.surface is None
    assert not window.vtk_view.actor.GetVisibility()
    assert not window.save_project_action.isEnabled()
    assert not window.save_project_as_action.isEnabled()
    assert not window.remesh_panel.remesh_button.isEnabled()
    assert not window.cut_panel.start_button.isEnabled()
    assert source_path.exists()


def test_main_window_reopens_saved_mesh_cfd_result_and_view_state(
    qtbot,
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    mesh_path = tmp_path / "mesh" / "volume.msh"
    project_path = tmp_path / "vessel.femxstudio"
    job_directory = tmp_path / "cfd" / "run-001"
    result_directory = job_directory / "result"
    mesh_path.parent.mkdir()
    _write_stl(source_path)
    _write_valid_cfd_result(result_directory)
    session = StudioSession()
    session.load_surface(source_path)
    generated = session.generate_volume_mesh(mesh_path, 0.4)
    view = CfdResultViewState(
        velocity_component="x",
        fixed_color_range=True,
        color_range_minimum=-0.2,
        color_range_maximum=2.5,
        time_step_index=0,
        slice_visible=True,
        slice_axis="z",
        slice_position=0.25,
        slice_smoothing=False,
        slice_widget_visible=False,
        slice_context_visible=False,
    )
    session.set_cfd_result(job_directory, result_directory, view)
    session.save_project(project_path)
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.open_project(project_path)

    assert window.cfd_panel.mesh_summary is not None
    assert window.cfd_panel.mesh_summary.output_path == generated.output_path
    assert window.volume_mesh_output_item is not None
    assert window.volume_mesh_output_item.text(0) == "volume.msh"
    assert window.meshing_panel.output_path == str(generated.output_path)
    assert window.meshing_panel.target_size == pytest.approx(0.4)
    assert window.cfd_flow_series is not None
    assert window.cfd_flow_series.times == (0.0, 0.25)
    assert window.cfd_result_item is not None
    assert window.cfd_result_item.text(0) == "flow.xdmf"
    assert window.cfd_result_item.checkState(0) == Qt.CheckState.Checked
    assert (
        window._geometry_tree_items["geometry-0000"].checkState(0)
        == Qt.CheckState.Unchecked
    )
    assert not window.vtk_view.actor.GetVisibility()
    assert window.cfd_panel._result_available
    assert window.cfd_panel.velocity_component == "x"
    assert window.cfd_panel.fixed_color_range_checkbox.isChecked()
    assert window.cfd_panel.color_range_minimum_spin.value() == pytest.approx(-0.2)
    assert window.cfd_panel.color_range_maximum_spin.value() == pytest.approx(2.5)
    assert window.cfd_panel.current_time_step == 0
    assert window.cfd_panel.slice_checkbox.isChecked()
    assert window.cfd_panel.slice_axis == "z"
    assert window.cfd_panel.slice_position == pytest.approx(0.25, abs=0.01)
    assert not window.cfd_panel.slice_smooth_checkbox.isChecked()
    assert not window.cfd_panel.slice_widget_checkbox.isChecked()
    assert not window.cfd_panel.slice_context_checkbox.isChecked()
    assert window.vtk_view.flow_component == "x"
    assert window.vtk_view.flow_range_fixed
    assert window.vtk_view.flow_slice_enabled
    assert not window.vtk_view.actor.GetVisibility()
    assert (
        window.vtk_view.actor.GetProperty().GetRepresentationAsString() == "Wireframe"
    )
    assert not window.session.is_dirty


def test_main_window_opens_and_reopens_a_direct_xdmf_result(
    qtbot,
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    result_directory = tmp_path / "results"
    project_path = tmp_path / "direct-result.femxstudio"
    _write_stl(source_path)
    _write_valid_cfd_result(result_directory)
    flow_path = result_directory / "flow.xdmf"
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(source_path))

    assert window.open_cfd_flow_result(flow_path)

    assert window.cfd_flow_series is not None
    assert window.cfd_flow_series.times == (0.0, 0.25)
    assert window.cfd_result_item is not None
    assert window.cfd_result_item.text(0) == "flow.xdmf"
    assert window.cfd_result_item.checkState(0) == Qt.CheckState.Checked
    active_item = window._geometry_tree_items["geometry-0000"]
    assert active_item.checkState(0) == Qt.CheckState.Unchecked
    assert not window.vtk_view.actor.GetVisibility()
    window.cfd_result_item.setCheckState(0, Qt.CheckState.Unchecked)
    assert not window.vtk_view.flow_actor.GetVisibility()
    assert not window.vtk_view.flow_scalar_bar.GetVisibility()
    active_item.setCheckState(0, Qt.CheckState.Checked)
    assert window.vtk_view.actor.GetVisibility()
    assert window.vtk_view.actor.GetProperty().GetRepresentationAsString() == "Surface"
    window.cfd_result_item.setCheckState(0, Qt.CheckState.Checked)
    assert active_item.checkState(0) == Qt.CheckState.Unchecked
    assert not window.vtk_view.actor.GetVisibility()
    assert window.vtk_view.flow_actor.GetVisibility()
    assert window.vtk_view.flow_scalar_bar.GetVisibility()
    assert window.session.cfd_result is not None
    assert window.session.cfd_result.flow_path == flow_path.resolve()
    assert window.session.cfd_result.job_directory is None
    assert window.session.cfd_result.result_directory is None
    window.cfd_panel.velocity_component_combo.setCurrentIndex(
        window.cfd_panel.velocity_component_combo.findData("y")
    )
    window.cfd_panel.result_time_slider.setValue(0)
    window.cfd_panel.slice_checkbox.setChecked(True)
    window.cfd_panel.slice_axis_combo.setCurrentText("Z")
    window.cfd_panel.slice_position_slider.setValue(60)
    assert window.save_project(project_path)

    restored = MainWindow()
    qtbot.addWidget(restored)
    assert restored.open_project(project_path)

    assert restored.cfd_flow_series is not None
    assert restored.cfd_flow_series.path == flow_path.resolve()
    assert restored.cfd_flow_series.times == (0.0, 0.25)
    assert restored.cfd_panel.velocity_component == "y"
    assert restored.cfd_panel.current_time_step == 0
    assert restored.cfd_panel.slice_checkbox.isChecked()
    assert restored.cfd_panel.slice_axis == "z"
    assert restored.cfd_panel.slice_position == pytest.approx(0.6)
    assert restored.session.cfd_result is not None
    assert restored.session.cfd_result.flow_path == flow_path.resolve()
    assert not restored.session.is_dirty


def test_main_window_opens_a_direct_xdmf_without_a_surface(
    qtbot,
    tmp_path: Path,
) -> None:
    result_directory = tmp_path / "results"
    _write_valid_cfd_result(result_directory)
    flow_path = result_directory / "flow.xdmf"
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.open_cfd_flow_result(flow_path)

    assert window.session.surface is None
    assert window.session.cfd_result is None
    assert window.cfd_flow_series is not None
    assert window.cfd_flow_series.path == flow_path.resolve()
    assert window.cfd_flow_series.times == (0.0, 0.25)
    assert window.cfd_result_item is not None
    assert window.cfd_result_item.text(0) == "flow.xdmf"
    assert window.cfd_panel._result_available


def test_main_window_keeps_project_open_when_saved_cfd_result_is_missing(
    qtbot,
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "vessel.stl"
    project_path = tmp_path / "vessel.femxstudio"
    job_directory = tmp_path / "cfd" / "run-001"
    result_directory = job_directory / "result"
    _write_stl(source_path)
    _write_valid_cfd_result(result_directory)
    session = StudioSession()
    session.load_surface(source_path)
    session.set_cfd_result(job_directory, result_directory)
    session.save_project(project_path)
    (result_directory / "status.json").unlink()
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.open_project(project_path)

    assert window.session.surface is not None
    assert window.cfd_result_item is not None
    assert window.cfd_result_item.text(0) == "result (missing)"
    assert not window.cfd_panel._result_available
    assert "Saved CFD result is unavailable" in window.activity_log.toPlainText()
    assert not window.session.is_dirty


def test_main_window_uses_custom_client_title_bar(qtbot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()

    assert window.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert not window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert window.windowTitle() == "femx-studio"
    assert window.window_title_bar.objectName() == "windowTitleBar"
    assert window.window_title_bar.title_label.text() == window.windowTitle()
    assert window.window_title_bar.close_button.objectName() == "windowCloseButton"
    assert window.statusBar().isHidden()
    assert [action.text() for action in window.app_menu_bar.actions()] == [
        "File",
        "Edit",
        "View",
        "Settings",
    ]
    assert window.fit_action.text() == "Fit"
    assert [
        action.text()
        for action in window.view_menu.actions()
        if not action.isSeparator()
    ] == ["Fit", "Theme", "Mesh Edges"]
    assert [action.text() for action in window.theme_menu.actions()] == [
        "Dark",
        "Light",
    ]
    assert window.theme_action_group.isExclusive()
    assert window.theme_actions[StudioTheme.LIGHT].isChecked()
    assert (
        window.undo_cut_action.shortcut().matches(
            QKeySequence(QKeySequence.StandardKey.Undo)
        )
        == QKeySequence.SequenceMatch.ExactMatch
    )
    assert not window.undo_cut_action.isEnabled()
    assert not window.mask().contains(QPoint(0, 0))
    assert not window.mask().contains(QPoint(5, 2))
    assert window.mask().contains(window.rect().center())
    assert window.main_splitter.handleWidth() == 3
    assert window.main_splitter.opaqueResize()
    assert window.main_splitter.count() == 3
    assert window.main_splitter.widget(0) is window.project_pane
    assert window.main_splitter.widget(1) is window.vtk_view
    assert window.main_splitter.widget(2) is window.properties_pane
    assert window.centralWidget().objectName() == "workspace"
    assert window.workspace_tabs.count() == 3
    assert [
        window.workspace_tabs.tabText(index)
        for index in range(window.workspace_tabs.count())
    ] == ["Model", "Mesh", "CFD"]
    assert window.workspace_tabs.currentIndex() == 0
    assert window.workspace_tabs.geometry().bottom() == (
        window.workspace_bar.rect().bottom()
    )
    assert all(
        window.workspace_tabs.tabRect(index).width() <= 76
        for index in range(window.workspace_tabs.count())
    )
    assert window.project_tree.topLevelItemCount() == 1
    assert window.project_tree.topLevelItem(0) is window.project_root_item
    assert window.project_root_item.text(0) == "Untitled"
    assert [
        window.project_root_item.child(index).text(0)
        for index in range(window.project_root_item.childCount())
    ] == ["Geometry", "Boundaries", "Mesh", "CFD"]
    assert window.project_pane.minimumWidth() == 160
    assert window.project_pane.maximumWidth() == 230
    project_margins = window.project_pane.layout().contentsMargins()
    assert (
        project_margins.left(),
        project_margins.top(),
        project_margins.right(),
        project_margins.bottom(),
    ) == (4, 5, 4, 4)
    assert window.project_pane.layout().spacing() == 3
    assert window.project_tree.indentation() == 12
    assert window.project_tree.iconSize() == QSize(13, 13)
    for item in (
        window.geometry_item,
        window.boundaries_item,
        window.mesh_item,
    ):
        icon = item.icon(0)
        assert not icon.isNull()
        image = icon.pixmap(window.project_tree.iconSize()).toImage()
        assert any(
            image.pixelColor(x_coordinate, y_coordinate).alpha() > 0
            for x_coordinate in range(image.width())
            for y_coordinate in range(image.height())
        )
        colors = [
            image.pixelColor(x_coordinate, y_coordinate)
            for x_coordinate in range(image.width())
            for y_coordinate in range(image.height())
            if image.pixelColor(x_coordinate, y_coordinate).alpha() > 0
        ]
        assert any(
            not (color.red() == color.green() == color.blue()) for color in colors
        )
    assert [
        window.mesh_item.child(index).text(0)
        for index in range(window.mesh_item.childCount())
    ] == ["Surface Mesh", "Volume Mesh"]
    assert [
        window.geometry_item.child(index).text(0)
        for index in range(window.geometry_item.childCount())
    ] == ["No geometry loaded"]
    assert window.project_root_item.isExpanded()
    assert not window.geometry_item.isExpanded()
    assert not window.boundaries_item.isExpanded()
    assert not window.mesh_item.isExpanded()
    assert window.project_tree.currentItem() is None
    assert not window.project_tree.selectedItems()
    assert window.properties_stack.count() == 6
    assert window.properties_stack.currentIndex() == 0
    assert window.properties_page_title.text() == ""
    assert window.properties_stack.isHidden()
    assert window.properties_empty_state.isVisible()
    assert "Select an item" in window.properties_empty_state.text()
    assert window.properties_stack.widget(0).widget().isAncestorOf(window.import_panel)
    assert window.properties_stack.widget(4).widget().isAncestorOf(window.cfd_panel)
    assert (
        window.properties_stack.widget(5)
        .widget()
        .isAncestorOf(window.cut_panel.editor_widget)
    )
    geometry_sections = window.property_sections[0]
    assert [section.title for section in geometry_sections] == [
        "Import Surface",
        "Geometry Tools",
        "Existing Openings",
    ]
    assert [section.is_expanded for section in geometry_sections] == [
        True,
        False,
        False,
    ]
    assert geometry_sections[0].toggle_button.arrowType() == Qt.ArrowType.DownArrow
    assert geometry_sections[1].toggle_button.arrowType() == Qt.ArrowType.RightArrow
    assert not geometry_sections[0].body.isHidden()
    assert geometry_sections[1].body.isHidden()
    geometry_sections[1].toggle_button.click()
    assert geometry_sections[0].is_expanded
    assert geometry_sections[1].is_expanded
    assert not geometry_sections[1].body.isHidden()
    geometry_sections[0].toggle_button.click()
    assert not geometry_sections[0].is_expanded
    assert geometry_sections[0].body.isHidden()
    window.project_tree.setCurrentItem(window.boundaries_item)
    assert window.properties_stack.isVisible()
    assert window.properties_empty_state.isHidden()
    assert window.properties_stack.currentIndex() == 2
    assert window.properties_page_title.text() == "Boundaries"
    assert (
        window.properties_stack.widget(2).widget().isAncestorOf(window.boundary_panel)
    )
    window.workspace_tabs.setCurrentIndex(1)
    assert window.project_tree.currentItem() is window.surface_mesh_item
    assert window.properties_stack.currentIndex() == 1
    assert window.properties_page_title.text() == "Surface Mesh"
    assert not window.activity_log.isVisible()
    assert window.activity_summary.text() == "Ready"
    window.activity_toggle.click()
    assert window.activity_log.isVisible()
    assert window.activity_toggle.arrowType() == Qt.ArrowType.DownArrow
    assert window.activity_log.toPlainText() == "Ready"
    window.activity_toggle.click()
    assert not window.activity_log.isVisible()
    assert window.activity_toggle.arrowType() == Qt.ArrowType.RightArrow

    controller = window.window_frame_controller
    resize_points = {
        QPoint(1, 1): Qt.Edge.TopEdge | Qt.Edge.LeftEdge,
        QPoint(window.width() // 2, 1): Qt.Edge.TopEdge,
        QPoint(window.width() - 2, 1): Qt.Edge.TopEdge | Qt.Edge.RightEdge,
        QPoint(1, window.height() // 2): Qt.Edge.LeftEdge,
        QPoint(window.width() - 2, window.height() // 2): Qt.Edge.RightEdge,
        QPoint(1, window.height() - 2): Qt.Edge.BottomEdge | Qt.Edge.LeftEdge,
        QPoint(window.width() // 2, window.height() - 2): Qt.Edge.BottomEdge,
        QPoint(window.width() - 2, window.height() - 2): (
            Qt.Edge.BottomEdge | Qt.Edge.RightEdge
        ),
    }
    for position, expected_edges in resize_points.items():
        assert controller.edges_at(window.mapToGlobal(position)) == expected_edges
    assert not controller.edges_at(window.mapToGlobal(window.rect().center()))

    original_geometry = window.geometry()
    controller._manual_resize_edges = Qt.Edge.RightEdge | Qt.Edge.BottomEdge
    controller._resize_origin = QPoint(0, 0)
    controller._resize_geometry = original_geometry
    controller._resize_manually(QPoint(30, 20))
    assert window.width() == original_geometry.width() + 30
    assert window.height() == original_geometry.height() + 20
    controller._manual_resize_edges = Qt.Edges()

    normal_geometry = window.geometry()
    window.window_title_bar.toggle_maximized()
    assert not window.isMaximized()
    assert window.property("framelessMaximized") is True
    assert window.geometry() == window.screen().availableGeometry()
    assert window.window_title_bar.maximize_button.text() == "❐"
    assert window.mask().isEmpty()
    assert not controller.edges_at(window.mapToGlobal(QPoint(1, 1)))
    window.window_title_bar.toggle_maximized()
    assert not window.isMaximized()
    assert window.property("framelessMaximized") is False
    assert window.geometry() == normal_geometry
    assert window.window_title_bar.maximize_button.text() == "□"
    assert not window.mask().contains(QPoint(0, 0))


def test_main_window_close_releases_vtk_resources_once(qtbot, monkeypatch) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    finalize_calls = []
    original_finalize = window.vtk_view.vtk_widget.Finalize

    def finalize() -> None:
        finalize_calls.append(None)
        original_finalize()

    monkeypatch.setattr(window.vtk_view.vtk_widget, "Finalize", finalize)

    assert window.close()
    assert window.vtk_view._shutdown_complete
    assert len(finalize_calls) == 1

    assert window.close()
    assert len(finalize_calls) == 1


def test_file_dialog_uses_compact_monochrome_tool_icons(qtbot) -> None:
    dialog = QFileDialog()
    qtbot.addWidget(dialog)

    _configure_file_dialog(dialog)

    assert dialog.testOption(QFileDialog.Option.DontUseNativeDialog)
    assert dialog.windowModality() == Qt.WindowModality.WindowModal
    assert dialog.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert dialog.contentsMargins().top() == 35
    assert dialog.window_title_bar.title_label.text() == dialog.windowTitle()
    assert not dialog.mask().contains(QPoint(0, 0))
    assert dialog.mask().contains(dialog.rect().center())
    for button in dialog.findChildren(QToolButton):
        assert button.iconSize() == QSize(10, 10)
    views = [
        *dialog.findChildren(QListView),
        *dialog.findChildren(QTreeView),
    ]
    assert views
    assert all(view.iconSize() == QSize(14, 14) for view in views)
    images = []
    for object_name in (
        "backButton",
        "forwardButton",
        "toParentButton",
        "newFolderButton",
        "listModeButton",
        "detailModeButton",
    ):
        button = dialog.findChild(QToolButton, object_name)
        assert button is not None
        images.append(button.icon().pixmap(button.iconSize()).toImage())
    provider = dialog.iconProvider()
    for icon_type in (
        QFileIconProvider.IconType.Computer,
        QFileIconProvider.IconType.Folder,
        QFileIconProvider.IconType.File,
    ):
        images.append(provider.icon(icon_type).pixmap(QSize(14, 14)).toImage())
    expected_color = dialog.palette().color(QPalette.ColorRole.ButtonText)
    for image in images:
        colors = [
            image.pixelColor(x_coordinate, y_coordinate)
            for x_coordinate in range(image.width())
            for y_coordinate in range(image.height())
            if image.pixelColor(x_coordinate, y_coordinate).alpha() >= 128
        ]
        assert colors
        assert all(
            max(
                abs(color.red() - expected_color.red()),
                abs(color.green() - expected_color.green()),
                abs(color.blue() - expected_color.blue()),
            )
            <= 2
            for color in colors
        )


@pytest.mark.parametrize(
    ("theme", "minimum_brightness", "maximum_brightness"),
    (
        (StudioTheme.DARK, 240, 255),
        (StudioTheme.LIGHT, 0, 40),
    ),
)
def test_file_dialog_icons_follow_active_theme(
    qtbot, qapp, theme: StudioTheme, minimum_brightness: int, maximum_brightness: int
) -> None:
    previous_palette = qapp.palette()
    previous_style_sheet = qapp.styleSheet()
    try:
        apply_theme(qapp, theme)
        dialog = QFileDialog()
        qtbot.addWidget(dialog)
        _configure_file_dialog(dialog)

        button = dialog.findChild(QToolButton, "newFolderButton")
        assert button is not None
        image = button.icon().pixmap(button.iconSize()).toImage()
        colors = [
            image.pixelColor(x_coordinate, y_coordinate)
            for x_coordinate in range(image.width())
            for y_coordinate in range(image.height())
            if image.pixelColor(x_coordinate, y_coordinate).alpha() > 0
        ]
        brightness = [max(color.red(), color.green(), color.blue()) for color in colors]
        assert brightness
        assert min(brightness) >= minimum_brightness
        assert max(brightness) <= maximum_brightness
    finally:
        qapp.setPalette(previous_palette)
        qapp.setStyleSheet(previous_style_sheet)


def test_vtk_view_uses_uniform_actor_color_for_single_boundary(qtbot) -> None:
    surface = open_cylinder_surface(resolution=8)
    view = VtkSurfaceView()
    qtbot.addWidget(view)

    view.set_surface(surface)

    assert not view.mapper.GetScalarVisibility()
    assert view.actor.GetProperty().GetColor() == pytest.approx(
        next(iter(surface.boundaries.values())).color
    )


def test_vtk_view_maps_multiple_boundary_colors_to_blocks(qtbot) -> None:
    surface = capped_cylinder_surface(resolution=8)
    view = VtkSurfaceView()
    qtbot.addWidget(view)

    theme_colors = viewer_colors_for(StudioTheme.LIGHT)
    assert view.renderer.GetGradientBackground()
    assert view.renderer.GetBackground() == pytest.approx(theme_colors.background)
    assert view.renderer.GetBackground2() == pytest.approx(theme_colors.background_top)
    assert not view.actor.GetProperty().GetEdgeVisibility()
    assert view.actor.GetProperty().GetEdgeColor() == pytest.approx(theme_colors.edge)
    assert view.actor.GetProperty().GetEdgeOpacity() == pytest.approx(0.6)
    assert view.openings_actor.GetProperty().GetColor() == pytest.approx(
        theme_colors.openings
    )
    assert view.selection_actor.GetProperty().GetColor() == pytest.approx(
        theme_colors.selection
    )
    assert view.cut_representation.GetPlaneProperty().GetColor() == pytest.approx(
        theme_colors.cut_plane
    )
    view.set_mesh_edges_visible(True)
    view.set_mesh_edge_width(0.4)
    view.set_mesh_edge_opacity(0.35)
    assert view.actor.GetProperty().GetEdgeVisibility()
    assert view.actor.GetProperty().GetLineWidth() == pytest.approx(0.4)
    assert view.actor.GetProperty().GetEdgeOpacity() == pytest.approx(0.35)
    with pytest.raises(ValueError, match="positive and finite"):
        view.set_mesh_edge_width(0.0)
    with pytest.raises(ValueError, match="between zero and one"):
        view.set_mesh_edge_opacity(1.1)
    assert view.selection_mapper.GetResolveCoincidentTopology() == 1
    factor = reference(0.0)
    units = reference(0.0)
    view.selection_mapper.GetRelativeCoincidentTopologyLineOffsetParameters(
        factor,
        units,
    )
    assert (float(factor), float(units)) == (-1.0, -1.0)
    assert view.selection_actor.GetProperty().GetLineWidth() == pytest.approx(1.5)
    assert view.selection_actor.GetProperty().GetRenderLinesAsTubes()
    assert view.interactor.GetInteractorStyle().GetClassName() == (
        "vtkInteractorStyleTrackballCamera"
    )
    view.set_surface(surface)

    blocks = view.mapper.GetInputDataObject(0, 0)
    attributes = view.mapper.GetCompositeDataDisplayAttributes()
    assert blocks.GetNumberOfBlocks() == len(surface.boundaries)
    assert not view.mapper.GetScalarVisibility()
    assert not view.display_poly_data.GetCellData().GetArray("boundary_color")
    assert (
        sum(
            blocks.GetBlock(index).GetNumberOfCells()
            for index in range(blocks.GetNumberOfBlocks())
        )
        == surface.num_triangles
    )
    for index, boundary in enumerate(surface.boundaries.values()):
        block = blocks.GetBlock(index)
        assert attributes.HasBlockColor(block)
        assert attributes.GetBlockColor(block) == pytest.approx(boundary.color)

    view.start_plane_cut()
    view.cancel_plane_cut()
    restored_blocks = view.mapper.GetInputDataObject(0, 0)
    assert restored_blocks.GetNumberOfBlocks() == len(surface.boundaries)

    view.set_selected_boundary(1)
    assert view.selection_actor.GetVisibility()
    assert view.selection_actor.GetProperty().GetLineWidth() == pytest.approx(1.5)
    assert view.selection_actor.GetProperty().GetRenderLinesAsTubes()
    view.set_selected_boundary(0)
    assert view.selected_boundary_id == 0
    assert view.selection_poly_data is not None
    assert view.selection_actor.GetVisibility()
    assert view.selection_actor.GetProperty().GetLineWidth() == pytest.approx(1.5)
    assert view.selection_actor.GetProperty().GetRenderLinesAsTubes()
    assert view.actor.GetProperty().GetOpacity() == pytest.approx(1.0)
    assert view.actor.GetForceOpaque()
    assert view.selection_actor.GetForceOpaque()


def test_vtk_view_fits_camera_before_rendering_a_new_surface(
    qtbot, monkeypatch
) -> None:
    view = VtkSurfaceView()
    qtbot.addWidget(view)
    camera_distances = []
    monkeypatch.setattr(
        view,
        "_render_if_visible",
        lambda: camera_distances.append(view.renderer.GetActiveCamera().GetDistance()),
    )

    view.set_surface(capped_cylinder_surface())

    assert len(camera_distances) == 1
    assert camera_distances[0] == pytest.approx(
        view.renderer.GetActiveCamera().GetDistance()
    )
    assert camera_distances[0] > 1.0


def test_view_menu_switches_widget_and_gradient_viewer_themes(qtbot, qapp) -> None:
    previous_palette = qapp.palette()
    previous_style_sheet = qapp.styleSheet()
    window = MainWindow(theme=StudioTheme.DARK)
    qtbot.addWidget(window)
    changed: list[str] = []
    window.theme_changed.connect(changed.append)
    try:
        window.theme_actions[StudioTheme.LIGHT].trigger()

        assert window.current_theme is StudioTheme.LIGHT
        assert window.theme_actions[StudioTheme.LIGHT].isChecked()
        assert not window.theme_actions[StudioTheme.DARK].isChecked()
        assert qapp.palette().color(QPalette.ColorRole.Window).name() == "#e6e8ea"
        light_colors = viewer_colors_for(StudioTheme.LIGHT)
        assert window.vtk_view.renderer.GetGradientBackground()
        assert window.vtk_view.renderer.GetBackground() == pytest.approx(
            light_colors.background
        )
        assert window.vtk_view.renderer.GetBackground2() == pytest.approx(
            light_colors.background_top
        )

        window.theme_actions[StudioTheme.DARK].trigger()

        assert window.current_theme is StudioTheme.DARK
        assert (
            window.theme_action_group.checkedAction()
            is (window.theme_actions[StudioTheme.DARK])
        )
        assert qapp.palette().color(QPalette.ColorRole.Window).name() == "#070707"
        dark_colors = viewer_colors_for(StudioTheme.DARK)
        assert window.vtk_view.renderer.GetBackground() == pytest.approx(
            dark_colors.background
        )
        assert window.vtk_view.renderer.GetBackground2() == pytest.approx(
            dark_colors.background_top
        )
        assert changed == ["light", "dark"]
    finally:
        qapp.setPalette(previous_palette)
        qapp.setStyleSheet(previous_style_sheet)


def test_main_window_controls_mesh_edge_overlay(qtbot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.findChild(QToolBar, "mainToolBar") is None
    assert window.mesh_edges_action.isCheckable()
    assert not window.mesh_edges_action.isChecked()
    assert not window.mesh_display_panel.edges_checkbox.isChecked()
    assert not window.mesh_display_panel.edge_width_spin.isEnabled()
    assert not window.mesh_display_panel.edge_opacity_spin.isEnabled()
    assert window.mesh_display_panel.edge_width_spin.minimum() == pytest.approx(0.1)
    assert window.mesh_display_panel.edge_opacity_spin.value() == 60
    assert (
        window.properties_stack.widget(1)
        .widget()
        .isAncestorOf(window.mesh_display_panel)
    )

    window.mesh_edges_action.trigger()
    assert window.mesh_edges_action.isChecked()
    assert window.vtk_view.actor.GetProperty().GetEdgeVisibility()
    assert window.mesh_display_panel.edges_checkbox.isChecked()
    assert window.mesh_display_panel.edge_width_spin.isEnabled()
    assert window.mesh_display_panel.edge_opacity_spin.isEnabled()
    window.mesh_display_panel.edge_width_spin.setValue(0.3)
    window.mesh_display_panel.edge_opacity_spin.setValue(35)
    assert window.vtk_view.actor.GetProperty().GetLineWidth() == pytest.approx(0.3)
    assert window.vtk_view.actor.GetProperty().GetEdgeOpacity() == pytest.approx(0.35)

    window.mesh_display_panel.edges_checkbox.click()
    assert not window.mesh_edges_action.isChecked()
    assert not window.vtk_view.actor.GetProperty().GetEdgeVisibility()
    assert not window.mesh_display_panel.edge_width_spin.isEnabled()
    assert not window.mesh_display_panel.edge_opacity_spin.isEnabled()


def test_vtk_view_previews_flips_and_cancels_plane_cut(qtbot) -> None:
    assert vtkCutter().GetClassName() == "vtkCutter"
    view = VtkSurfaceView()
    qtbot.addWidget(view)
    view.set_surface(capped_cylinder_surface(resolution=8))

    view.start_plane_cut()
    origin, normal, keep_positive = view.plane_cut_parameters()
    view.cut_triangles.Update()

    assert view.cut_active
    assert view.cut_widget.GetEnabled()
    assert origin == pytest.approx((0.0, 0.0, 1.0))
    assert normal == pytest.approx((0.0, 0.0, 1.0))
    assert keep_positive
    assert view.cut_triangles.GetOutput().GetBounds()[4] == pytest.approx(1.0)
    assert len(view.cut_candidates) == 1
    assert view.selected_cut_candidate_ids == {0}
    assert view.plane_cut_candidate_points() is None
    assert view.cut_candidate_actors[0].GetVisibility()
    selected_color = view.cut_candidate_actors[0].GetProperty().GetColor()

    view._set_hovered_cut_candidate(0)
    selected_hover_color = view.cut_candidate_actors[0].GetProperty().GetColor()
    assert selected_hover_color == pytest.approx(
        view._cut_candidate_selected_hover_color
    )
    assert selected_hover_color != pytest.approx(selected_color)

    view.toggle_cut_candidate(0)
    assert not view.selected_cut_candidate_ids
    unselected_hover_color = view.cut_candidate_actors[0].GetProperty().GetColor()
    assert unselected_hover_color == pytest.approx(view._cut_candidate_hover_color)
    assert unselected_hover_color != pytest.approx(selected_hover_color)
    view._set_hovered_cut_candidate(None)
    assert view.cut_candidate_actors[0].GetProperty().GetColor() == pytest.approx(
        view._cut_candidate_color
    )
    with pytest.raises(RuntimeError, match="select at least one"):
        view.plane_cut_candidate_points()
    view.select_all_cut_candidates()
    assert view.selected_cut_candidate_ids == {0}

    view.flip_plane_cut_side()
    view.cut_triangles.Update()

    assert view.plane_cut_parameters()[2] is False
    assert view.cut_triangles.GetOutput().GetBounds()[5] == pytest.approx(1.0)

    view.cancel_plane_cut()

    assert not view.cut_active
    assert not view.cut_widget.GetEnabled()
    restored_blocks = view.mapper.GetInputDataObject(0, 0)
    assert restored_blocks.GetNumberOfBlocks() == 3


def test_opening_workflow_updates_overlay_caps_and_boundaries(
    qtbot, tmp_path: Path
) -> None:
    path = tmp_path / "open-vessel.stl"
    writer = vtkSTLWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(open_cylinder_surface(resolution=12).poly_data)
    writer.SetFileTypeToASCII()
    assert writer.Write() == 1

    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(path), "mm")

    assert window.detect_openings()
    assert not window.meshing_panel.generate_button.isEnabled()
    assert window.openings_panel.table.rowCount() == 2
    assert window.openings_panel.cap_all_button.isEnabled()
    assert window.vtk_view.openings_actor.GetVisibility()
    assert window.vtk_view.openings_poly_data.GetNumberOfLines() == 2

    assert window.cap_openings()
    assert window.openings_panel.table.rowCount() == 0
    assert not window.openings_panel.cap_all_button.isEnabled()
    assert not window.vtk_view.openings_actor.GetVisibility()
    assert window.boundary_panel.table.rowCount() == 3
    assert window.boundary_panel.table.columnCount() == 3
    assert window.boundary_panel.apply_button.text() == "Apply"
    assert [
        window.boundary_panel.table.horizontalHeaderItem(column).text()
        for column in range(3)
    ] == ["Tag name", "Source", "Triangles"]
    assert window.validation_panel.status_value.text() == "Ready for volume meshing"
    assert window.meshing_panel.generate_button.isEnabled()

    assert window.boundaries_item.childCount() == 3
    boundary_tree_item = window._boundary_tree_items[1]
    window.project_tree.setCurrentItem(boundary_tree_item)
    assert window.workspace_tabs.currentIndex() == 0
    assert window.properties_stack.currentIndex() == 2
    assert window.properties_page_title.text() == boundary_tree_item.text(0)
    assert window.boundary_panel.selected_boundary_id == 1
    assert window.vtk_view.selected_boundary_id == 1
    assert window.vtk_view.selection_actor.GetVisibility()
    selected_triangles = window.session.surface.triangles()[
        window.session.surface.boundary_ids() == 1
    ]
    expected_edges = {
        tuple(sorted((int(triangle[index]), int(triangle[(index + 1) % 3]))))
        for triangle in selected_triangles
        for index in range(3)
    }
    assert window.vtk_view.selection_poly_data.GetNumberOfPolys() == 0
    assert window.vtk_view.selection_poly_data.GetNumberOfLines() == len(expected_edges)

    window.boundary_panel.name_edit.setText("inlet")
    window.boundary_panel.apply_button.click()

    assert window.session.surface.boundaries[1].name == "inlet"
    assert window.boundary_panel.table.item(0, 0).text() == "inlet"
    assert window._boundary_tree_items[1].text(0) == "inlet"
    assert window.boundary_panel.selected_boundary_id == 1
    assert window.vtk_view.selected_boundary_id == 1

    window.boundary_panel.table.clearSelection()

    assert window.boundary_panel.selected_boundary_id is None
    assert window.vtk_view.selected_boundary_id is None
    assert not window.vtk_view.selection_actor.GetVisibility()
    assert not window.boundary_panel.name_edit.isEnabled()
    assert window.project_tree.currentItem() is window.boundaries_item

    window.boundary_panel.table.selectRow(1)
    assert window.project_tree.currentItem() is window._boundary_tree_items[2]


def test_boundary_panel_toggles_selected_row_on_second_click(qtbot) -> None:
    panel = BoundaryPanel()
    qtbot.addWidget(panel)
    panel.resize(520, 420)
    panel.set_surface(capped_cylinder_surface(resolution=8))
    panel.show()
    qtbot.waitExposed(panel)

    selected_cell = panel.table.visualRect(panel.table.model().index(1, 0))
    assert selected_cell.isValid()

    qtbot.mouseClick(
        panel.table.viewport(),
        Qt.MouseButton.LeftButton,
        pos=selected_cell.center(),
    )
    assert panel.selected_boundary_id == 1
    assert panel.name_edit.isEnabled()

    qtbot.mouseClick(
        panel.table.viewport(),
        Qt.MouseButton.LeftButton,
        pos=selected_cell.center(),
    )
    assert panel.selected_boundary_id is None
    assert not panel.name_edit.isEnabled()

    qtbot.mouseClick(
        panel.table.viewport(),
        Qt.MouseButton.LeftButton,
        pos=selected_cell.center(),
    )
    assert panel.selected_boundary_id == 1


def test_plane_cut_workflow_applies_caps_and_undoes(qtbot, tmp_path: Path) -> None:
    path = tmp_path / "vessel.stl"
    _write_stl(path)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(path), "mm")
    original = window.session.surface
    assert window.properties_stack.currentIndex() == 0
    assert window.cut_panel.start_button.isEnabled()
    assert window.project_tree.isEnabled()
    assert window.workspace_tabs.isEnabled()

    assert window.start_plane_cut()
    assert window.vtk_view.cut_active
    assert window.properties_stack.currentIndex() == 5
    assert window.properties_page_title.text() == "Geometry › Cut Plane"
    assert not window.project_tree.isEnabled()
    assert not window.workspace_tabs.isEnabled()
    editor_layout = window.cut_panel.editor_widget.layout()
    action_layout = editor_layout.itemAt(1).layout()
    assert action_layout.itemAt(0).widget() is window.cut_panel.apply_button
    assert action_layout.itemAt(1).widget() is window.cut_panel.cancel_button
    assert editor_layout.itemAt(2).widget().text() == "Kept side"
    side_layout = editor_layout.itemAt(3).layout()
    assert side_layout.itemAt(0).widget() is window.cut_panel.normal_side_button
    assert side_layout.itemAt(1).widget() is window.cut_panel.opposite_side_button
    assert window.cut_panel.normal_side_button.isChecked()
    assert not window.cut_panel.opposite_side_button.isChecked()
    assert not window.undo_cut_action.isEnabled()
    assert window.cut_panel.apply_button.text() == "Apply"
    assert window.cut_panel.apply_button.isEnabled()
    assert window.cut_panel.intersections_status.text().startswith("1 of 1 selected")
    assert not window.cut_panel.select_all_button.isEnabled()
    assert window.cut_panel.clear_selection_button.isEnabled()

    window.cut_panel.clear_selection_button.click()
    assert not window.cut_panel.apply_button.isEnabled()
    assert window.cut_panel.intersections_status.text().startswith("0 of 1 selected")
    assert window.cut_panel.select_all_button.isEnabled()
    window.cut_panel.select_all_button.click()
    assert window.cut_panel.apply_button.isEnabled()

    window.cut_panel.opposite_side_button.click()
    assert not window.vtk_view.plane_cut_parameters()[2]
    window.cut_panel.normal_side_button.click()
    assert window.vtk_view.plane_cut_parameters()[2]
    assert window.apply_plane_cut()

    assert not window.vtk_view.cut_active
    assert window.properties_stack.currentIndex() == 0
    assert window.properties_page_title.text() == "Plane Cut 1 [Active]"
    assert window.project_tree.isEnabled()
    assert window.workspace_tabs.isEnabled()
    assert window.session.surface is not original
    assert len(window.session.openings) == 1
    assert window.openings_panel.cap_all_button.isEnabled()
    assert window.undo_cut_action.isEnabled()
    assert window.validation_panel.status_value.text().startswith("Open surface")

    assert window.start_plane_cut()
    assert not window.undo_cut_action.isEnabled()
    window.cancel_plane_cut()
    assert window.properties_stack.currentIndex() == 0
    assert window.project_tree.isEnabled()
    assert window.workspace_tabs.isEnabled()
    assert window.undo_cut_action.isEnabled()

    first_cut_surface = window.session.surface
    assert window.start_plane_cut()
    assert window.apply_plane_cut()
    assert window.session.surface is not first_cut_surface
    assert window.undo_cut_action.isEnabled()

    assert window.cap_openings()
    created_id = max(window.session.surface.boundaries)
    assert window.session.surface.boundaries[created_id].source is BoundarySource.CUT
    assert window.session.surface.boundaries[created_id].color == pytest.approx(
        (0.90, 0.55, 0.55)
    )
    assert window.validation_panel.status_value.text() == "Ready for volume meshing"

    window.undo_cut_action.trigger()
    assert window.session.surface is first_cut_surface
    assert window.undo_cut_action.isEnabled()

    window.undo_cut_action.trigger()
    assert window.session.surface is original
    assert not window.undo_cut_action.isEnabled()


def test_remesh_panel_updates_complete_surface_and_undoes(
    qtbot, tmp_path: Path
) -> None:
    path = tmp_path / "vessel.stl"
    _write_stl(path)
    window = MainWindow()
    qtbot.addWidget(window)

    assert not window.remesh_panel.remesh_button.isEnabled()
    assert window.load_surface(str(path), "mm")
    original = window.session.surface
    original_triangle_count = original.num_triangles
    assert window.remesh_panel.remesh_button.isEnabled()
    assert window.remesh_panel.target_size_spin.suffix() == " mm"
    assert not hasattr(window.remesh_panel, "smoothing_slider")

    window.remesh_panel.target_size_spin.setValue(0.35)
    window.remesh_panel.remesh_button.click()

    assert window.session.surface is not original
    assert window.session.surface.num_triangles > original_triangle_count
    assert window.remesh_panel.undo_button.isEnabled()
    assert window.remesh_panel.status_value.text().startswith("Remeshed ")
    assert window.validation_panel.status_value.text() == "Ready for volume meshing"

    window.remesh_panel.undo_button.click()

    assert window.session.surface is original
    assert not window.remesh_panel.undo_button.isEnabled()


def test_generates_volume_mesh_from_main_window(qtbot, tmp_path: Path) -> None:
    path = tmp_path / "vessel.stl"
    output = tmp_path / "generated.msh"
    _write_stl(path)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_surface(str(path), "mm")
    window.meshing_panel.set_output_path(str(output))
    window.meshing_panel.target_size_spin.setValue(0.4)

    assert window.meshing_panel.generate_button.isEnabled()
    window.meshing_panel.generate_button.click()

    assert output.is_file()
    assert window.meshing_panel.generate_button.isEnabled()
    assert window.meshing_panel.status_value.text().startswith("generated.msh:")
    assert "tetrahedra" in window.statusBar().currentMessage()
    assert window.volume_mesh_output_item is not None
    assert window.volume_mesh_output_item.text(0) == "generated.msh"
    assert window.volume_mesh_output_item.parent() is window.volume_mesh_item
