"""Main-window wiring and labeled-surface display tests."""

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFileIconProvider,
    QListView,
    QToolBar,
    QToolButton,
    QTreeView,
)
from vtk import vtkCutter, vtkPLYWriter, vtkSTLWriter
from vtkmodules.vtkCommonCore import reference
from vtk.util.numpy_support import vtk_to_numpy

from studio.gui import MainWindow, VtkSurfaceView
from studio.gui.main_window import _configure_file_dialog
from studio.gui.panels import BoundaryPanel
from studio.gui.theme import StudioTheme, apply_theme, viewer_colors_for
from studio.model import BoundarySource, BoundaryType
from tests.helpers import capped_cylinder_surface, open_cylinder_surface


def _write_stl(path: Path) -> None:
    writer = vtkSTLWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(capped_cylinder_surface(resolution=12).poly_data)
    writer.SetFileTypeToASCII()
    assert writer.Write() == 1


def test_main_window_loads_stl_and_updates_workflow_panels(qtbot,
                                                           tmp_path: Path
    ) -> None:
    path = tmp_path / "vessel.stl"
    _write_stl(path)
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.import_panel.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    assert window.import_panel.coordinate_unit_label.text() == "Coordinates"
    assert "no built-in length unit" in window.import_panel.unit_combo.toolTip()
    assert window.import_panel.browse_button.minimumWidth() == (
        window.import_panel.import_button.minimumWidth()
    )
    pointer_screen = QGuiApplication.screenAt(QCursor.pos())
    available = (pointer_screen or window.screen()).availableGeometry()
    assert window.width() <= available.width()
    assert window.height() <= available.height()
    assert available.contains(window.geometry().center())
    assert not window.fit_action.isEnabled()
    assert window.load_stl(str(path), "cm")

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
    assert window.source_surface_item.text(0) == "vessel.stl"
    assert [
        window.boundaries_item.child(index).text(0)
        for index in range(window.boundaries_item.childCount())
    ] == ["wall"]
    assert "Loaded vessel.stl" in window.activity_log.toPlainText()


def test_main_window_loads_ply(qtbot,
                               tmp_path: Path
    ) -> None:
    path = tmp_path / "vessel.ply"
    writer = vtkPLYWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(capped_cylinder_surface(resolution=12).poly_data)
    writer.SetFileTypeToASCII()
    assert writer.Write() == 1
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.open_action.text() == "Open Surface…"
    assert (
        window.import_panel.path_edit.placeholderText() == "Select an STL or PLY file"
    )
    assert window.load_surface(str(path), "mm")

    assert window.vtk_view.surface is window.session.surface
    assert window.import_panel.path_edit.text() == str(path.resolve())
    assert window.validation_panel.status_value.text() == "Ready for volume meshing"


def test_main_window_saves_and_reopens_an_edited_project(qtbot,
                                                          tmp_path: Path
    ) -> None:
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
    assert window.update_boundary(0, "vessel_wall", BoundaryType.WALL.value)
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
    assert restored_window.session.surface.boundaries[0].name == "vessel_wall"
    assert restored_window.save_project_action.isEnabled()
    assert not restored_window.session.is_dirty


def test_main_window_uses_black_client_title_bar(qtbot) -> None:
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
    assert window.theme_actions[StudioTheme.DARK].isChecked()
    assert window.undo_cut_action.shortcut().matches(
        QKeySequence(QKeySequence.StandardKey.Undo)
    ) == QKeySequence.SequenceMatch.ExactMatch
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
    ] == ["Geometry", "Boundaries", "Mesh", "Simulation"]
    assert window.project_pane.minimumWidth() == 118
    assert window.project_pane.maximumWidth() == 158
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
            not (color.red() == color.green() == color.blue())
            for color in colors
        )
    assert [
        window.mesh_item.child(index).text(0)
        for index in range(window.mesh_item.childCount())
    ] == ["Surface Mesh", "Volume Mesh"]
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
    assert window.properties_stack.widget(0).widget().isAncestorOf(
        window.import_panel
    )
    assert window.properties_stack.widget(4).widget().isAncestorOf(
        window.cfd_panel
    )
    assert window.properties_stack.widget(5).widget().isAncestorOf(
        window.cut_panel.editor_widget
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
    assert window.properties_stack.widget(2).widget().isAncestorOf(
        window.boundary_panel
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
    qtbot.mouseMove(window, QPoint(1, window.height() // 2))
    assert QApplication.overrideCursor() is None
    qtbot.mouseMove(window.vtk_view.vtk_widget, window.vtk_view.rect().center())
    assert QApplication.overrideCursor() is None

    cursor_shapes = {
        Qt.Edge.LeftEdge: Qt.CursorShape.SizeHorCursor,
        Qt.Edge.TopEdge: Qt.CursorShape.SizeVerCursor,
        Qt.Edge.TopEdge | Qt.Edge.LeftEdge: Qt.CursorShape.SizeFDiagCursor,
        Qt.Edge.TopEdge | Qt.Edge.RightEdge: Qt.CursorShape.SizeBDiagCursor,
    }
    for edges, expected_shape in cursor_shapes.items():
        controller._set_resize_cursor(edges, window)
        assert window.cursor().shape() == expected_shape
        assert QApplication.overrideCursor().shape() == expected_shape
    controller._restore_cursor()
    assert window.cursor().shape() == Qt.CursorShape.ArrowCursor
    assert QApplication.overrideCursor() is None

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
    for image in images:
        colors = [
            image.pixelColor(x_coordinate, y_coordinate)
            for x_coordinate in range(image.width())
            for y_coordinate in range(image.height())
            if image.pixelColor(x_coordinate, y_coordinate).alpha() > 0
        ]
        assert colors
        assert all(
            max(color.red(), color.green(), color.blue())
            - min(color.red(), color.green(), color.blue())
            <= 5
            for color in colors
        )


@pytest.mark.parametrize(
    ("theme", "minimum_brightness", "maximum_brightness"),
    (
        (StudioTheme.DARK, 240, 255),
        (StudioTheme.LIGHT, 0, 40),
    ),
)
def test_file_dialog_icons_follow_active_theme(qtbot,
                                                qapp,
                                                theme: StudioTheme,
                                                minimum_brightness: int,
                                                maximum_brightness: int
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
        brightness = [
            max(color.red(), color.green(), color.blue())
            for color in colors
        ]
        assert brightness
        assert min(brightness) >= minimum_brightness
        assert max(brightness) <= maximum_brightness
    finally:
        qapp.setPalette(previous_palette)
        qapp.setStyleSheet(previous_style_sheet)


def test_vtk_view_maps_boundary_metadata_to_cell_colors(qtbot) -> None:
    surface = capped_cylinder_surface(resolution=8)
    view = VtkSurfaceView()
    qtbot.addWidget(view)

    theme_colors = viewer_colors_for(StudioTheme.DARK)
    assert view.renderer.GetGradientBackground()
    assert view.renderer.GetBackground() == pytest.approx(theme_colors.background)
    assert view.renderer.GetBackground2() == pytest.approx(
        theme_colors.background_top
    )
    assert not view.actor.GetProperty().GetEdgeVisibility()
    assert view.actor.GetProperty().GetEdgeColor() == pytest.approx(
        theme_colors.edge
    )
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
    assert view.actor.GetProperty().GetEdgeVisibility()
    assert view.actor.GetProperty().GetLineWidth() == pytest.approx(0.4)
    with pytest.raises(ValueError, match="positive and finite"):
        view.set_mesh_edge_width(0.0)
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

    color_array = view.display_poly_data.GetCellData().GetArray("boundary_color")
    colors = vtk_to_numpy(color_array)
    labels = surface.boundary_ids()
    for boundary_id, boundary in surface.boundaries.items():
        expected = np.asarray([round(value * 255) for value in boundary.color])
        assert np.all(colors[labels == boundary_id] == expected)

    view.set_selected_boundary(1)
    assert view.selection_actor.GetVisibility()
    assert view.selection_actor.GetProperty().GetLineWidth() == pytest.approx(1.5)
    assert view.selection_actor.GetProperty().GetRenderLinesAsTubes()
    view.set_selected_boundary(0)
    assert view.selected_boundary_id == 0
    assert view.selection_poly_data is not None
    assert view.selection_actor.GetVisibility()
    assert view.selection_actor.GetProperty().GetLineWidth() == pytest.approx(1.0)
    assert not view.selection_actor.GetProperty().GetRenderLinesAsTubes()
    assert view.actor.GetProperty().GetOpacity() == pytest.approx(1.0)
    assert view.actor.GetForceOpaque()
    assert view.selection_actor.GetForceOpaque()

    view.vtk_widget.HideCursor()
    assert view.vtk_widget.cursor().shape() is Qt.CursorShape.ArrowCursor
    view.vtk_widget.setCursor(Qt.CursorShape.BlankCursor)
    view.vtk_widget.ShowCursor()
    assert view.vtk_widget.cursor().shape() is Qt.CursorShape.ArrowCursor


def test_view_menu_switches_widget_and_gradient_viewer_themes(qtbot,
                                                               qapp
    ) -> None:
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
        assert window.theme_action_group.checkedAction() is (
            window.theme_actions[StudioTheme.DARK]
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
    assert window.mesh_display_panel.edge_width_spin.minimum() == pytest.approx(0.1)
    assert window.properties_stack.widget(1).widget().isAncestorOf(
        window.mesh_display_panel
    )

    window.mesh_edges_action.trigger()
    assert window.mesh_edges_action.isChecked()
    assert window.vtk_view.actor.GetProperty().GetEdgeVisibility()
    assert window.mesh_display_panel.edges_checkbox.isChecked()
    assert window.mesh_display_panel.edge_width_spin.isEnabled()
    window.mesh_display_panel.edge_width_spin.setValue(0.3)
    assert window.vtk_view.actor.GetProperty().GetLineWidth() == pytest.approx(0.3)

    window.mesh_display_panel.edges_checkbox.click()
    assert not window.mesh_edges_action.isChecked()
    assert not window.vtk_view.actor.GetProperty().GetEdgeVisibility()
    assert not window.mesh_display_panel.edge_width_spin.isEnabled()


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

    view.flip_plane_cut_side()
    view.cut_triangles.Update()

    assert view.plane_cut_parameters()[2] is False
    assert view.cut_triangles.GetOutput().GetBounds()[5] == pytest.approx(1.0)

    view.cancel_plane_cut()

    assert not view.cut_active
    assert not view.cut_widget.GetEnabled()
    assert view.mapper.GetInput() is view.display_poly_data


def test_opening_workflow_updates_overlay_caps_and_boundaries(qtbot,
                                                              tmp_path: Path
    ) -> None:
    path = tmp_path / "open-vessel.stl"
    writer = vtkSTLWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(open_cylinder_surface(resolution=12).poly_data)
    writer.SetFileTypeToASCII()
    assert writer.Write() == 1

    window = MainWindow()
    qtbot.addWidget(window)
    assert window.load_stl(str(path), "mm")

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
    assert window.boundary_panel.table.columnCount() == 4
    assert window.boundary_panel.apply_button.text() == "Apply"
    assert [
        window.boundary_panel.table.horizontalHeaderItem(column).text()
        for column in range(4)
    ] == ["Name", "Type", "Source", "Triangles"]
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
    assert window.vtk_view.selection_poly_data.GetNumberOfLines() == len(
        expected_edges
    )

    window.boundary_panel.name_edit.setText("inlet")
    window.boundary_panel.type_combo.setCurrentText("inlet")
    window.boundary_panel.apply_button.click()

    assert window.session.surface.boundaries[1].name == "inlet"
    assert window.session.surface.boundaries[1].kind.value == "inlet"
    assert window.boundary_panel.table.item(1, 0).text() == "inlet"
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
    assert window.project_tree.currentItem() is window._boundary_tree_items[1]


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


def test_plane_cut_workflow_applies_caps_and_undoes(qtbot,
                                                    tmp_path: Path
    ) -> None:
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

    window.cut_panel.opposite_side_button.click()
    assert not window.vtk_view.plane_cut_parameters()[2]
    window.cut_panel.normal_side_button.click()
    assert window.vtk_view.plane_cut_parameters()[2]
    assert window.apply_plane_cut()

    assert not window.vtk_view.cut_active
    assert window.properties_stack.currentIndex() == 0
    assert window.properties_page_title.text() == path.name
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


def test_remesh_panel_updates_complete_surface_and_undoes(qtbot,
                                                          tmp_path: Path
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


def test_generates_volume_mesh_from_main_window(qtbot,
                                                tmp_path: Path
    ) -> None:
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
    assert window.meshing_panel.status_value.text().startswith("Wrote ")
    assert "tetrahedra" in window.statusBar().currentMessage()
    assert window.volume_mesh_output_item is not None
    assert window.volume_mesh_output_item.text(0) == "generated.msh"
    assert window.volume_mesh_output_item.parent() is window.volume_mesh_item
