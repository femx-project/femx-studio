import json
import sys
from pathlib import Path

from vtk import vtkDoubleArray, vtkPoints, vtkTetra, vtkUnstructuredGrid

from studio.gui import MainWindow
from studio.gui.vtk_view import VtkSurfaceView
from studio.integration import CfdCommand, CfdJobState
from studio.meshing import GmshMeshSummary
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

    assert view.flow_actor.GetVisibility()
    assert view.flow_actor.GetScale() == (1000.0, 1000.0, 1000.0)
    assert view.flow_mapper.GetScalarRange() == (0.0, 0.3)


def test_main_window_creates_and_runs_cfd_job(qtbot,
                                              tmp_path: Path,
                                              monkeypatch
    ) -> None:
    script = tmp_path / "fake_forward.py"
    script.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "output = Path(args[args.index('--output') + 1])\n"
        "output.mkdir(parents=True)\n"
        "(output / 'flow.xdmf').write_text('<Xdmf/>\\n')\n"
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
    monkeypatch.setattr(
        CfdCommand,
        "conda",
        lambda _environment: CfdCommand(sys.executable, (str(script),)),
    )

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

    window = MainWindow()
    qtbot.addWidget(window)
    window.session.surface = surface
    window.session.surface_changed.emit(surface)
    window.session.mesh_generated.emit(mesh)
    window.cfd_panel.job_edit.setText(str(tmp_path / "job"))

    assert window.cfd_panel.run_button.isEnabled()
    assert window.run_cfd()
    qtbot.waitUntil(
        lambda: window.cfd_job.state == CfdJobState.COMPLETED,
        timeout=5000,
    )

    case = json.loads((tmp_path / "job" / "case.yaml").read_text())
    assert case["inlet"]["boundary"] == "inlet"
    assert case["mesh"]["length_unit"] == "m"
    assert window.cfd_result_item is not None
    assert window.cfd_result_item.text(0) == "flow.xdmf"
    assert window.cfd_panel.status_value.text().startswith("Completed:")
    assert "solving" in window.activity_log.toPlainText()
