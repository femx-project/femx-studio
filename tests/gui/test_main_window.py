"""Main-window wiring and labeled-surface display tests."""

from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor, QGuiApplication
from vtk import vtkPLYWriter, vtkSTLWriter
from vtk.util.numpy_support import vtk_to_numpy

from femx_studio.gui import MainWindow, VtkSurfaceView
from tests.helpers import capped_cylinder_surface, open_cylinder_surface


def _write_stl(path: Path) -> None:
    writer = vtkSTLWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(capped_cylinder_surface(resolution=12).poly_data)
    writer.SetFileTypeToASCII()
    assert writer.Write() == 1


def test_main_window_loads_stl_and_updates_workflow_panels(
    qtbot,
    tmp_path: Path,
) -> None:
    path = tmp_path / "vessel.stl"
    _write_stl(path)
    window = MainWindow()
    qtbot.addWidget(window)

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


def test_main_window_loads_ply(qtbot, tmp_path: Path) -> None:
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


def test_vtk_view_maps_boundary_metadata_to_cell_colors(qtbot) -> None:
    surface = capped_cylinder_surface(resolution=8)
    view = VtkSurfaceView()
    qtbot.addWidget(view)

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

    view.vtk_widget.HideCursor()
    assert view.vtk_widget.cursor().shape() is Qt.CursorShape.ArrowCursor


def test_opening_workflow_updates_overlay_caps_and_boundaries(
    qtbot,
    tmp_path: Path,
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
    assert window.openings_panel.table.rowCount() == 2
    assert window.openings_panel.cap_all_button.isEnabled()
    assert window.vtk_view.openings_actor.GetVisibility()
    assert window.vtk_view.openings_poly_data.GetNumberOfLines() == 2

    assert window.cap_openings()
    assert window.openings_panel.table.rowCount() == 0
    assert not window.openings_panel.cap_all_button.isEnabled()
    assert not window.vtk_view.openings_actor.GetVisibility()
    assert window.boundary_panel.table.rowCount() == 3
    assert window.validation_panel.status_value.text() == "Ready for volume meshing"

    window.boundary_panel.table.selectRow(1)
    assert window.boundary_panel.selected_boundary_id == 1
    assert window.vtk_view.selected_boundary_id == 1
    assert window.vtk_view.selection_actor.GetVisibility()
    assert window.vtk_view.selection_poly_data.GetNumberOfPolys() > 0

    window.boundary_panel.name_edit.setText("inlet")
    window.boundary_panel.type_combo.setCurrentText("inlet")
    window.boundary_panel.apply_button.click()

    assert window.session.surface.boundaries[1].name == "inlet"
    assert window.session.surface.boundaries[1].kind.value == "inlet"
    assert window.boundary_panel.table.item(1, 1).text() == "inlet"
    assert window.boundary_panel.selected_boundary_id == 1
    assert window.vtk_view.selected_boundary_id == 1
