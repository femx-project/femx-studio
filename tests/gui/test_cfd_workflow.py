import json
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox
from vtk import vtkDoubleArray, vtkPoints, vtkTetra, vtkUnstructuredGrid

from studio.gui import MainWindow
from studio.gui.main_window import _CfdRuntimeDialog
from studio.gui.panels import CfdPanel, CfdPanelPage
from studio.gui.vtk_view import VtkSurfaceView
from studio.integration import CfdJobState, CfdRuntimeLocator
from studio.meshing import GmshMeshSummary
from studio.model import CfdBoundaryConditionKind, SurfaceModel
from tests.helpers import capped_cylinder_surface


def test_view_displays_velocity_result_in_surface_units(qtbot) -> None:
    points = vtkPoints()
    points.InsertNextPoint(0.0, 0.0, 0.0)
    points.InsertNextPoint(0.001, 0.0, 0.0)
    points.InsertNextPoint(0.0, 0.001, 0.0)
    points.InsertNextPoint(0.0, 0.0, 0.001)
    cell = vtkTetra()
    for index in range(4):
        cell.GetPointIds().SetId(index, index)
    flow = vtkUnstructuredGrid()
    flow.SetPoints(points)
    flow.InsertNextCell(cell.GetCellType(), cell.GetPointIds())
    velocity = vtkDoubleArray()
    velocity.SetName("velocity")
    velocity.SetNumberOfComponents(3)
    for value in (0.0, 0.1, 0.2, 0.3):
        velocity.InsertNextTuple3(value, 0.0, 0.0)
    flow.GetPointData().AddArray(velocity)

    view = VtkSurfaceView()
    qtbot.addWidget(view)
    view.set_flow_result(flow, "mm")

    assert view.orientation_widget.GetOrientationMarker() is view.orientation_axes
    assert view.orientation_widget.GetViewport() == pytest.approx(
        (0.015, 0.015, 0.15, 0.15)
    )
    assert view.flow_actor.GetVisibility()
    assert view.flow_actor.GetScale() == (1000.0, 1000.0, 1000.0)
    assert view.renderer.GetActiveCamera().GetFocalPoint() == pytest.approx(
        (0.5, 0.5, 0.5)
    )
    assert view.flow_mapper.GetScalarRange() == (0.0, 0.3)
    assert not view.flow_mapper.GetInterpolateScalarsBeforeMapping()
    assert view.flow_automatic_range == (0.0, 0.3)
    assert view.flow_lookup_table.GetVectorMode() == 0
    assert view.flow_scalar_bar.GetVisibility()
    assert view.flow_scalar_bar.GetTitle() == "Magnitude [m/s]"
    assert view.flow_scalar_bar.GetOrientation() == 1
    assert view.flow_scalar_bar.GetTextPosition() == 1
    assert view.flow_scalar_bar.GetNumberOfLabels() == 5
    assert view.flow_scalar_bar.GetLabelFormat() == "%.3g"
    assert view.flow_scalar_bar.GetVerticalTitleSeparation() == 6
    for text_property in (
        view.flow_scalar_bar.GetTitleTextProperty(),
        view.flow_scalar_bar.GetLabelTextProperty(),
    ):
        assert text_property.GetFontFamilyAsString() in {"File", "Times"}
        if text_property.GetFontFamilyAsString() == "File":
            assert Path(text_property.GetFontFile()).name.casefold() == "times.ttf"
        assert not text_property.GetItalic()
        assert not text_property.GetBold()
        assert text_property.GetOrientation() == 0.0
    assert view.flow_scalar_bar_widget.GetEnabled()
    assert view.flow_scalar_bar_widget.GetRepositionable()
    assert view.flow_scalar_bar_widget.GetResizable()
    scalar_bar_representation = view.flow_scalar_bar_widget.GetScalarBarRepresentation()
    assert scalar_bar_representation.GetOrientation() == 1
    assert scalar_bar_representation.GetPosition() == pytest.approx((0.88, 0.33))
    assert scalar_bar_representation.GetPosition2() == pytest.approx((0.10, 0.34))
    low_color = view.flow_lookup_table.GetTableValue(0)
    high_color = view.flow_lookup_table.GetTableValue(255)
    assert low_color[2] > low_color[0]
    assert high_color[0] > high_color[2]
    green_dominant_colors = sum(
        color[1] > 1.15 * color[0] and color[1] > 1.15 * color[2]
        for color in (
            view.flow_lookup_table.GetTableValue(index) for index in range(256)
        )
    )
    assert green_dominant_colors < 48

    view.set_flow_visible(False)

    assert not view.flow_actor.GetVisibility()
    assert not view.flow_scalar_bar.GetVisibility()
    assert not view.flow_scalar_bar_widget.GetEnabled()
    assert view.actor.GetProperty().GetRepresentationAsString() == "Surface"

    view.set_flow_visible(True)

    assert view.flow_actor.GetVisibility()
    assert view.flow_scalar_bar.GetVisibility()
    assert view.flow_scalar_bar_widget.GetEnabled()
    assert view.actor.GetProperty().GetRepresentationAsString() == "Wireframe"

    view.set_flow_component("x")

    assert view.flow_lookup_table.GetVectorMode() == 1
    assert view.flow_lookup_table.GetVectorComponent() == 0
    assert view.flow_mapper.GetScalarRange() == (-0.3, 0.3)
    assert view.flow_scalar_bar.GetTitle() == "X component [m/s]"

    view.set_flow_color_range(True, -0.1, 0.2)
    assert view.flow_mapper.GetScalarRange() == (-0.1, 0.2)

    view.set_flow_color_range(False, -0.1, 0.2)
    assert view.flow_mapper.GetScalarRange() == (-0.3, 0.3)

    view.set_flow_slice(True, "x", 0.25)
    view.flow_slice_valid_cells.Update()

    assert view.flow_mapper.GetInputAlgorithm() == view.flow_slice_valid_cells
    assert view.flow_mapper.GetInterpolateScalarsBeforeMapping()
    assert view.flow_context_actor.GetVisibility()
    assert view.flow_context_mapper.GetInput() is flow
    assert view.flow_context_actor.GetProperty().GetOpacity() == pytest.approx(0.13)
    assert view.flow_slice_widget.GetEnabled()
    assert view.flow_slice_plane.GetNormal() == (1.0, 0.0, 0.0)
    assert view.flow_slice_plane.GetOrigin()[0] == pytest.approx(0.00025)
    assert view.flow_slice_representation.GetOrigin()[0] == pytest.approx(0.25)
    assert view.flow_slice_grid.GetXResolution() == 256
    assert view.flow_slice_grid.GetYResolution() == 256
    assert view.flow_slice_valid_cells.GetOutput().GetNumberOfCells() > 0
    assert (
        view.flow_slice_valid_cells.GetOutput().GetPointData().GetArray("velocity")
        is not None
    )

    view.set_flow_visible(False)

    assert not view.flow_actor.GetVisibility()
    assert not view.flow_scalar_bar.GetVisibility()
    assert not view.flow_context_actor.GetVisibility()
    assert not view.flow_slice_widget.GetEnabled()

    view.set_flow_visible(True)

    assert view.flow_actor.GetVisibility()
    assert view.flow_scalar_bar.GetVisibility()
    assert view.flow_context_actor.GetVisibility()
    assert view.flow_slice_widget.GetEnabled()

    view.set_flow_slice_widget_visible(False)

    assert not view.flow_slice_widget.GetEnabled()
    assert view.flow_mapper.GetInputAlgorithm() == view.flow_slice_valid_cells

    view.set_flow_slice_widget_visible(True)

    assert view.flow_slice_widget.GetEnabled()

    view.set_flow_slice_context_visible(False)

    assert not view.flow_context_actor.GetVisibility()
    assert view.flow_mapper.GetInputAlgorithm() == view.flow_slice_valid_cells

    view.set_flow_slice_smoothing(False)
    view.flow_slice_cutter.Update()

    assert view.flow_mapper.GetInputAlgorithm() == view.flow_slice_cutter
    assert not view.flow_mapper.GetInterpolateScalarsBeforeMapping()
    assert view.flow_slice_cutter.GetOutput().GetNumberOfPoints() > 0

    view.flow_slice_representation.SetOrigin((0.4, 0.5, 0.5))
    view.flow_slice_representation.SetNormal((1.0, 1.0, 0.0))
    with qtbot.waitSignal(view.flow_slice_position_changed) as manual_position_signal:
        view._move_flow_slice_plane()
    view.flow_slice_cutter.Update()

    assert manual_position_signal.args[0] == pytest.approx(0.9)
    assert view.flow_slice_plane.GetOrigin() == pytest.approx((0.0004, 0.0005, 0.0005))
    assert view.flow_slice_plane.GetNormal() == pytest.approx(
        (2.0**-0.5, 2.0**-0.5, 0.0)
    )
    assert view.flow_slice_cutter.GetOutput().GetNumberOfPoints() > 0

    previous_origin = view.flow_slice_plane.GetOrigin()
    previous_normal = view.flow_slice_plane.GetNormal()
    view.set_flow_slice_position(0.7)
    translated_origin = view.flow_slice_plane.GetOrigin()

    assert view.flow_slice_plane.GetNormal() == pytest.approx(previous_normal)
    assert translated_origin[0] - previous_origin[0] == pytest.approx(
        translated_origin[1] - previous_origin[1]
    )
    assert translated_origin[2] == pytest.approx(previous_origin[2])
    assert view.flow_slice_position == pytest.approx(0.7)

    view.set_flow_slice_smoothing(True)
    view.flow_slice_valid_cells.Update()

    assert view.flow_mapper.GetInputAlgorithm() == view.flow_slice_valid_cells
    assert view.flow_slice_valid_cells.GetOutput().GetNumberOfCells() > 0

    updated_flow = vtkUnstructuredGrid()
    updated_flow.DeepCopy(flow)
    view.update_flow_result(updated_flow)

    assert view.flow_slice_plane.GetOrigin() == pytest.approx(translated_origin)
    assert view.flow_context_mapper.GetInput() is updated_flow
    assert view.flow_slice_probe.GetSource() is updated_flow
    assert not view.flow_context_actor.GetVisibility()

    view.set_flow_slice_context_visible(True)

    assert view.flow_context_actor.GetVisibility()

    view.set_flow_slice(False, "z", 0.5)

    assert not view.flow_slice_widget.GetEnabled()
    assert not view.flow_context_actor.GetVisibility()
    assert view.flow_mapper.GetInput() is updated_flow
    assert not view.flow_mapper.GetInterpolateScalarsBeforeMapping()


def test_cfd_result_controls_emit_display_settings(qtbot) -> None:
    panel = CfdPanel()
    qtbot.addWidget(panel)

    assert not panel.velocity_component_combo.isEnabled()
    assert not panel.slice_checkbox.isEnabled()

    panel.set_result_available(True)
    panel.set_automatic_color_range(-0.25, 0.75)
    assert panel.color_range_minimum_spin.value() == -0.25
    assert panel.color_range_maximum_spin.value() == 0.75
    assert not panel.color_range_minimum_spin.isEnabled()
    with qtbot.waitSignal(panel.color_range_changed) as fixed_range_signal:
        panel.fixed_color_range_checkbox.setChecked(True)

    assert fixed_range_signal.args == [True, -0.25, 0.75]
    assert panel.color_range_minimum_spin.isEnabled()
    with qtbot.waitSignal(panel.color_range_changed) as changed_range_signal:
        panel.color_range_maximum_spin.setValue(0.5)

    assert changed_range_signal.args == [True, -0.25, 0.5]
    with qtbot.waitSignal(panel.color_range_changed) as automatic_range_signal:
        panel.fixed_color_range_checkbox.setChecked(False)

    assert automatic_range_signal.args == [False, -0.25, 0.5]
    assert not panel.color_range_minimum_spin.isEnabled()
    with qtbot.waitSignal(panel.velocity_component_changed) as component_signal:
        panel.velocity_component_combo.setCurrentIndex(2)

    assert component_signal.args == ["y"]

    panel.fixed_color_range_checkbox.setChecked(False)
    panel.set_automatic_color_range(2.0, 2.0 + 1.0e-12)

    assert (
        panel.color_range_minimum_spin.value() < panel.color_range_maximum_spin.value()
    )
    assert panel.result_view_state.color_range_minimum < 2.0
    assert panel.result_view_state.color_range_maximum > 2.0

    with qtbot.waitSignal(panel.slice_changed) as slice_signal:
        panel.slice_checkbox.setChecked(True)

    assert slice_signal.args == [True, "x", 0.5]
    assert panel.slice_axis_field_label.text() == "Axis"
    assert panel.slice_position_field_label.text() == "Position"
    assert panel.slice_axis_combo.isEnabled()
    assert panel.slice_position_slider.isEnabled()
    assert panel.slice_smooth_checkbox.isEnabled()
    assert panel.slice_widget_checkbox.isEnabled()
    assert panel.slice_context_checkbox.isEnabled()

    with qtbot.waitSignal(panel.slice_smoothing_changed) as slice_smoothing_signal:
        panel.slice_smooth_checkbox.setChecked(False)

    assert slice_smoothing_signal.args == [False]

    with qtbot.waitSignal(
        panel.slice_widget_visibility_changed
    ) as slicer_visibility_signal:
        panel.slice_widget_checkbox.setChecked(False)

    assert slicer_visibility_signal.args == [False]

    with qtbot.waitSignal(
        panel.slice_context_visibility_changed
    ) as context_visibility_signal:
        panel.slice_context_checkbox.setChecked(False)

    assert context_visibility_signal.args == [False]

    with qtbot.waitSignal(panel.slice_position_changed) as moved_signal:
        panel.slice_position_slider.setValue(35)

    assert moved_signal.args == [0.35]
    assert panel.slice_position_label.text() == "35%"

    panel.set_slice_position(0.72)

    assert panel.slice_position_slider.value() == 72
    assert panel.slice_position_label.text() == "72%"


def test_cfd_result_time_series_controls_emit_saved_steps(qtbot) -> None:
    panel = CfdPanel()
    qtbot.addWidget(panel)

    panel.set_result_times((0.0, 0.05, 0.1))

    assert panel.current_time_step == 2
    assert panel.result_time_label.text() == "Step 3 / 3 · t = 0.1 s"
    assert panel.result_time_slider.isEnabled()
    assert panel.play_time_button.isEnabled()
    assert not panel.previous_time_button.icon().isNull()
    assert not panel.play_time_button.icon().isNull()
    assert not panel.next_time_button.icon().isNull()
    assert panel.play_time_button.text() == ""
    play_icon_key = panel.play_time_button.icon().cacheKey()
    with qtbot.waitSignal(panel.time_step_changed) as previous_signal:
        panel.previous_time_button.click()

    assert previous_signal.args == [1]
    assert panel.result_time_label.text() == "Step 2 / 3 · t = 0.05 s"

    panel.result_time_slider.setValue(2)
    with qtbot.waitSignal(panel.time_step_changed) as restart_signal:
        panel.play_time_button.click()

    assert restart_signal.args == [0]
    assert panel.result_playback_timer.isActive()
    assert panel.play_time_button.icon().cacheKey() != play_icon_key
    assert panel.play_time_button.toolTip() == "Pause time-series playback"
    panel.stop_result_playback()


def test_selecting_cfd_page_resets_properties_scroll_to_top(qtbot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    scroll_bar = window.cfd_scroll_area.verticalScrollBar()
    scroll_bar.setRange(0, 100)
    scroll_bar.setValue(80)

    window.project_tree.setCurrentItem(window.cfd_results_item)
    qtbot.waitUntil(lambda: scroll_bar.value() == 0)

    assert window.cfd_panel.current_page is CfdPanelPage.RESULTS


def test_cfd_panel_separates_case_workflow_into_focused_pages(qtbot) -> None:
    panel = CfdPanel()
    qtbot.addWidget(panel)

    assert panel.current_page is CfdPanelPage.SETUP
    assert panel.page_widgets[CfdPanelPage.SETUP].isAncestorOf(panel.density_spin)
    assert panel.page_widgets[CfdPanelPage.BOUNDARIES].isAncestorOf(
        panel.boundary_table
    )
    assert panel.page_widgets[CfdPanelPage.SOLVER].isAncestorOf(panel.backend_combo)
    assert panel.page_widgets[CfdPanelPage.RUN].isAncestorOf(panel.run_button)
    assert panel.page_widgets[CfdPanelPage.RESULTS].isAncestorOf(
        panel.velocity_component_combo
    )

    panel.set_page(CfdPanelPage.RESULTS)

    assert panel.current_page is CfdPanelPage.RESULTS


def test_cfd_advanced_solver_settings_and_parallel_processes(qtbot) -> None:
    panel = CfdPanel()
    qtbot.addWidget(panel)

    assert panel.advanced_widget.isHidden()
    assert panel.backend_combo.currentText() == "PETSc"
    assert panel.process_count_spin.isEnabled()
    assert panel.petsc_options_editor.table.horizontalHeaderItem(0).text() == (
        "Option name"
    )
    assert panel.petsc_options_editor.table.item(0, 0).text() == "ksp_type"

    panel.process_count_spin.setValue(4)
    panel.advanced_button.click()

    assert not panel.advanced_widget.isHidden()
    assert panel.setup.mpi_processes == 4
    assert panel.setup.solver_backend == "petsc"

    panel.petsc_options_editor.table.item(0, 1).setText("gmres")

    assert panel.setup.petsc_options[0].value == "gmres"

    panel.backend_combo.setCurrentIndex(panel.backend_combo.findData("resolve-cuda"))

    assert panel.process_count_spin.value() == 1
    assert not panel.process_count_spin.isEnabled()
    assert not panel.petsc_options_editor.table.isEnabled()
    assert panel.resolve_options_editor.table.isEnabled()
    assert panel.resolve_options_editor.table.item(0, 0).text() == "solve"
    assert panel.setup.solver_backend == "resolve-cuda"


def test_cfd_runtime_setting_is_outside_the_case_panel(qtbot, tmp_path: Path) -> None:
    executable = tmp_path / "runtime" / "bin" / "femx-cfd"
    executable.parent.mkdir(parents=True)
    executable.write_text(f"#!{sys.executable}\n", encoding="utf-8")
    executable.chmod(0o755)
    settings = QSettings(
        str(tmp_path / "settings.ini"),
        QSettings.Format.IniFormat,
    )
    locator = CfdRuntimeLocator(settings, tmp_path / "application", {})
    window = MainWindow(settings=settings, cfd_runtime_locator=locator)
    qtbot.addWidget(window)

    assert not hasattr(window.cfd_panel, "environment_edit")
    assert window.cfd_runtime_action.text() == "CFD Runtime…"

    dialog = _CfdRuntimeDialog(locator, window)
    qtbot.addWidget(dialog)
    assert dialog.executable_edit.placeholderText() == "Automatic detection"
    assert dialog.layout().indexOf(dialog.executable_label) < (
        dialog.layout().indexOf(dialog.status_label)
    )
    assert dialog.layout().indexOf(dialog.status_label) < (
        dialog.layout().indexOf(dialog.status_value)
    )

    dialog.executable_edit.setText(str(executable))
    assert "Detected" in dialog.status_value.text()
    dialog.test_button.click()
    assert dialog.status_value.text().startswith("Testing ")
    assert not dialog.test_button.isEnabled()
    qtbot.waitUntil(
        lambda: "is available" in dialog.status_value.text(),
        timeout=5000,
    )
    assert dialog.test_button.isEnabled()
    dialog.accept()

    assert locator.configured_executable == str(executable.resolve())


def test_cfd_runtime_dialog_reports_automatic_conda_detection(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    environment_root = tmp_path / "conda" / "envs"
    active = environment_root / "femx-studio"
    active.mkdir(parents=True)
    executable = environment_root / "femx-cfd-test" / "bin" / "femx-cfd"
    executable.parent.mkdir(parents=True)
    executable.write_text(f"#!{sys.executable}\n", encoding="utf-8")
    executable.chmod(0o755)
    monkeypatch.setattr(
        "studio.integration.cfd_runtime.shutil.which",
        lambda _name: None,
    )
    locator = CfdRuntimeLocator(
        QSettings(
            str(tmp_path / "settings.ini"),
            QSettings.Format.IniFormat,
        ),
        tmp_path / "application",
        {"CONDA_PREFIX": str(active)},
    )
    dialog = _CfdRuntimeDialog(locator)
    qtbot.addWidget(dialog)

    dialog.automatic_button.click()

    assert dialog.executable_edit.text() == ""
    assert "Automatic detection found" in dialog.status_value.text()
    assert str(executable.resolve()) in dialog.status_value.text()


def test_selecting_cfd_boundary_keeps_forward_cfd_workspace(qtbot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    surface = capped_cylinder_surface()
    window.session.surface = surface
    window.session.surface_changed.emit(surface)

    window.workspace_tabs.setCurrentIndex(2)
    assert window.project_tree.currentItem() is window.cfd_setup_item
    assert [
        window.cfd_item.child(index).text(0)
        for index in range(window.cfd_item.childCount())
    ] == [
        "Physics",
        "Boundary Conditions",
        "Solver",
        "Run",
        "Results",
    ]
    window.project_tree.setCurrentItem(window.cfd_boundaries_item)
    window.cfd_panel.boundary_table.selectRow(0)

    assert window.workspace_tabs.currentIndex() == 2
    assert window.project_tree.currentItem() is window.cfd_boundaries_item
    assert window.properties_stack.currentIndex() == 4
    assert window.cfd_panel.current_page is CfdPanelPage.BOUNDARIES
    assert window.vtk_view.selected_boundary_id == 0


def test_cfd_panel_explains_every_run_requirement(qtbot, tmp_path: Path) -> None:
    panel = CfdPanel()
    qtbot.addWidget(panel)
    surface = capped_cylinder_surface()
    mesh_path = tmp_path / "mesh.msh"
    mesh_path.write_text("mesh\n", encoding="utf-8")
    mesh = GmshMeshSummary(
        output_path=mesh_path,
        num_nodes=20,
        num_tetrahedra=10,
        boundary_element_counts={"wall": 4, "inlet": 2, "outlet": 2},
        boundary_physical_tags={"wall": 1, "inlet": 2, "outlet": 3},
        volume_physical_tag=1,
        log=(),
    )
    panel.set_surface(surface)
    condition_combo = panel._condition_widgets[1][0]
    assert condition_combo.itemText(condition_combo.findData("velocity_inlet")) == (
        "Velocity"
    )
    assert condition_combo.itemText(condition_combo.findData("pressure")) == "Pressure"
    assert condition_combo.findData("no_slip") == -1
    for boundary_id, kind in (
        (0, CfdBoundaryConditionKind.VELOCITY_INLET),
        (1, CfdBoundaryConditionKind.VELOCITY_INLET),
        (2, CfdBoundaryConditionKind.PRESSURE),
    ):
        combo = panel._condition_widgets[boundary_id][0]
        combo.setCurrentIndex(combo.findData(kind.value))

    assert panel.readiness_labels["boundaries"].property("readiness") == "ready"
    assert panel.readiness_labels["boundaries"].text().endswith("— Complete")
    assert panel._condition_widgets[1][1].cleanText() == "0"
    assert panel.status_value.text() == "Set one positive velocity boundary"
    panel._condition_widgets[1][1].setValue(0.2)

    assert panel.status_value.text() == (
        "Generate or import a current volume mesh for CFD"
    )
    panel.set_mesh_summary(mesh)
    assert panel.status_value.text() == "Choose a CFD job directory"
    assert panel.run_button.toolTip() == "Choose a CFD job directory"

    panel.job_edit.setText(str(tmp_path / "new-job"))

    assert panel.status_value.text() == (
        "Case is ready; configure a CFD runtime to run it"
    )
    assert panel.readiness_labels["runtime"].property("readiness") == "pending"
    panel.set_runtime_status(True, "test runtime")
    assert panel.status_value.text() == "Ready to create and run a CFD case"
    assert panel.run_button.isEnabled()
    assert panel.readiness_labels["runtime"].property("readiness") == "ready"

    failed_job = tmp_path / "new-job"
    failed_job.mkdir()
    (failed_job / "case.yaml").write_text("failed case\n", encoding="utf-8")
    panel.set_error("CFD failed: unavailable solver")

    assert panel.job_directory == str(failed_job)
    assert panel.run_button.isEnabled()


def test_zero_velocity_wall_and_positive_velocity_inlet_are_valid(qtbot) -> None:
    panel = CfdPanel()
    qtbot.addWidget(panel)
    surface = capped_cylinder_surface()
    panel.set_surface(surface)
    first_combo = panel._condition_widgets[0][0]
    second_combo = panel._condition_widgets[1][0]
    third_combo = panel._condition_widgets[2][0]

    first_combo.setCurrentIndex(first_combo.findData("velocity_inlet"))
    second_combo.setCurrentIndex(second_combo.findData("velocity_inlet"))
    panel._condition_widgets[1][1].setValue(0.1)
    third_combo.setCurrentIndex(third_combo.findData("pressure"))

    assert first_combo.currentData() == "velocity_inlet"
    assert second_combo.currentData() == "velocity_inlet"
    assert panel._condition_widgets[0][1].value() == 0.0
    assert panel._condition_widgets[1][1].value() == 0.1
    assert (
        sum(
            condition.kind is CfdBoundaryConditionKind.VELOCITY_INLET
            for condition in panel.setup.boundary_conditions
        )
        == 2
    )
    assert panel.setup.validation_error(surface.boundaries) is None


def test_cfd_panel_displays_live_pre_run_flow_estimates(qtbot, tmp_path: Path) -> None:
    panel = CfdPanel()
    qtbot.addWidget(panel)
    original = capped_cylinder_surface(resolution=24, radius=1.0, length=4.0)
    surface = SurfaceModel(
        original.poly_data,
        original.boundaries,
        length_unit="mm",
    )
    mesh_path = tmp_path / "mesh.msh"
    mesh_path.write_text("mesh\n", encoding="utf-8")
    mesh = GmshMeshSummary(
        output_path=mesh_path,
        num_nodes=20,
        num_tetrahedra=10,
        boundary_element_counts={"wall": 4, "inlet": 2, "outlet": 2},
        boundary_physical_tags={"wall": 1, "inlet": 2, "outlet": 3},
        volume_physical_tag=1,
        log=(),
        minimum_edge_length=0.4,
    )

    panel.set_surface(surface)
    for boundary_id, kind in (
        (0, CfdBoundaryConditionKind.VELOCITY_INLET),
        (1, CfdBoundaryConditionKind.VELOCITY_INLET),
        (2, CfdBoundaryConditionKind.PRESSURE),
    ):
        combo = panel._condition_widgets[boundary_id][0]
        combo.setCurrentIndex(combo.findData(kind.value))
    panel._condition_widgets[1][1].setValue(0.2)
    panel.set_mesh_summary(mesh)

    assert panel.reynolds_number_value.text() != "—"
    assert panel.estimated_cfl_value.text() == "0.5"
    assert panel.hydraulic_diameter_value.text().endswith(" mm")
    assert panel.minimum_edge_value.text() == "0.4 mm"
    assert panel.estimated_mean_velocity_value.text() == "0.1 m/s"
    assert panel.recommended_time_step_value.text() == "2 ms"
    assert panel.estimated_cfl_value.property("metricState") == "good"

    panel.time_step_spin.setValue(0.003)

    assert panel.estimated_cfl_value.text() == "1.5"
    assert panel.estimated_cfl_value.property("metricState") == "caution"
    assert "consider a smaller time step" in panel.flow_metrics_note.text()


def test_main_window_creates_and_runs_cfd_job(
    qtbot,
    tmp_path: Path,
) -> None:
    script = tmp_path / "fake_cfd.py"
    flow_xdmf = """<?xml version="1.0"?>
<Xdmf Version="2.0">
  <Domain>
    <Grid Name="flow" GridType="Uniform">
      <Topology TopologyType="Tetrahedron" NumberOfElements="1">
        <DataItem Dimensions="1 4" NumberType="Int" Format="XML">0 1 2 3</DataItem>
      </Topology>
      <Geometry GeometryType="XYZ">
        <DataItem Dimensions="4 3" NumberType="Float" Format="XML">
          0 0 0  1 0 0  0 1 0  0 0 1
        </DataItem>
      </Geometry>
      <Attribute Name="velocity" AttributeType="Vector" Center="Node">
        <DataItem Dimensions="4 3" NumberType="Float" Format="XML">
          1 0 0  1 0 0  1 0 0  1 0 0
        </DataItem>
      </Attribute>
    </Grid>
  </Domain>
</Xdmf>
"""
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "output = Path(args[args.index('--output') + 1])\n"
        "output.mkdir(parents=True)\n"
        f"(output / 'flow.xdmf').write_text({flow_xdmf!r})\n"
        "(output / 'flow.h5').write_text('data')\n"
        "(output / 'case.yaml').write_text('case')\n"
        "(output / 'status.json').write_text(json.dumps({"
        "'format': 'femx-cfd-forward-status', 'version': 1, "
        "'state': 'complete'}))\n"
        "(output / 'result.json').write_text(json.dumps({"
        "'format': 'femx-cfd-forward-result', 'version': 1, "
        "'flow': 'flow.xdmf', 'data': 'flow.h5', 'case': 'case.yaml'}))\n"
        "print(json.dumps({'type': 'stage', 'message': 'solving'}), flush=True)\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    settings = QSettings(
        str(tmp_path / "settings.ini"),
        QSettings.Format.IniFormat,
    )
    runtime_locator = CfdRuntimeLocator(settings, tmp_path / "application", {})
    runtime_locator.set_configured_executable(script)

    surface = capped_cylinder_surface(resolution=8)
    mesh_path = tmp_path / "generated.msh"
    mesh_path.write_text("mesh data\n", encoding="utf-8")
    mesh = GmshMeshSummary(
        output_path=mesh_path,
        num_nodes=20,
        num_tetrahedra=10,
        boundary_element_counts={"wall": 4, "inlet": 2, "outlet": 2},
        boundary_physical_tags={"wall": 1, "inlet": 2, "outlet": 3},
        volume_physical_tag=1,
        log=(),
    )

    window = MainWindow(
        settings=settings,
        cfd_runtime_locator=runtime_locator,
    )
    qtbot.addWidget(window)
    window.session.surface = surface
    window.session.surface_changed.emit(surface)
    for boundary_id, kind in (
        (0, CfdBoundaryConditionKind.VELOCITY_INLET),
        (1, CfdBoundaryConditionKind.VELOCITY_INLET),
        (2, CfdBoundaryConditionKind.PRESSURE),
    ):
        combo = window.cfd_panel._condition_widgets[boundary_id][0]
        combo.setCurrentIndex(combo.findData(kind.value))
    window.cfd_panel._condition_widgets[1][1].setValue(0.2)
    window.session.mesh_generated.emit(mesh)
    window.cfd_panel.job_edit.setText(str(tmp_path / "job"))

    assert window.cfd_panel.run_button.isEnabled()
    assert window.run_cfd()
    qtbot.waitUntil(
        lambda: window.cfd_job.state == CfdJobState.COMPLETED,
        timeout=5000,
    )

    case = json.loads((tmp_path / "job" / "case.yaml").read_text())
    inlet = next(
        condition for condition in case["boundary_conditions"] if "profile" in condition
    )
    assert inlet["boundary"] == "inlet"
    assert case["mesh"]["length_unit"] == "m"
    assert window.cfd_result_item is not None
    assert window.cfd_result_item.text(0) == "flow.xdmf"
    assert window.cfd_result_item.parent() is window.cfd_results_item
    assert window.project_tree.currentItem() is window.cfd_result_item
    assert window.cfd_panel.current_page is CfdPanelPage.RESULTS
    assert window.cfd_panel.status_value.text().startswith("Completed:")
    assert "solving" in window.activity_log.toPlainText()


def test_main_window_prepares_user_selected_cfd_job_action(
    qtbot, tmp_path: Path, monkeypatch
) -> None:
    directory = tmp_path / "run"
    directory.mkdir()
    (directory / "case.yaml").write_text("existing job\n", encoding="utf-8")
    window = MainWindow()
    qtbot.addWidget(window)
    window.cfd_panel.job_edit.setText(str(directory))
    monkeypatch.setattr(
        window,
        "_choose_existing_cfd_job_action",
        lambda _directory: "replace",
    )

    assert window._prepare_cfd_job_directory() == (directory, True)

    monkeypatch.setattr(
        window,
        "_choose_existing_cfd_job_action",
        lambda _directory: "cancel",
    )

    assert window._prepare_cfd_job_directory() is None


def test_existing_cfd_job_dialog_only_offers_replace_and_cancel(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    observed: list[str] = []
    monkeypatch.setattr(
        "studio.gui.main_window.is_cfd_job_directory",
        lambda _directory: True,
    )

    def choose_replace(dialog: QMessageBox) -> int:
        buttons = {button.text(): button for button in dialog.buttons()}
        observed.extend(buttons)
        assert dialog.defaultButton() is buttons["Cancel"]
        buttons["Replace"].click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", choose_replace)

    assert window._choose_existing_cfd_job_action(tmp_path / "run") == "replace"
    assert set(observed) == {"Replace", "Cancel"}
