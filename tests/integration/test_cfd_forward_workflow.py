import os
from pathlib import Path

import pytest

from studio.gui.vtk_view import VtkSurfaceView
from studio.integration import (
    CfdCaseOptions,
    CfdCommand,
    CfdJob,
    CfdJobState,
    load_cfd_result,
    read_final_flow,
    write_cfd_job,
)
from studio.meshing import MeshOptions, generate_mesh
from tests.helpers import capped_cylinder_surface


@pytest.mark.skipif(
    not os.environ.get("FEMX_CFD_CONDA_ENV"),
    reason="set FEMX_CFD_CONDA_ENV for the cross-project CFD test",
)
def test_studio_mesh_runs_through_installed_femx_forward(qtbot,
                                                         tmp_path: Path
    ) -> None:
    environment = os.environ["FEMX_CFD_CONDA_ENV"]
    surface = capped_cylinder_surface(resolution=12, radius=0.002, length=0.008)
    mesh = generate_mesh(
        surface,
        tmp_path / "generated.msh",
        MeshOptions(target_size=0.0015),
    )
    files = write_cfd_job(
        tmp_path / "job",
        surface,
        mesh,
        CfdCaseOptions(
            density=1050.0,
            dynamic_viscosity=0.0035,
            time_step=0.001,
            end_time=0.001,
            inlet_velocity=0.01,
            solver_backend="dense",
            petsc_options="",
        ),
    )
    job = CfdJob(CfdCommand.conda(environment))

    with qtbot.waitSignal(job.completed, timeout=60000):
        job.start(files.case_path, files.result_path)

    assert job.state == CfdJobState.COMPLETED
    result = load_cfd_result(files.result_path)
    flow = read_final_flow(result.flow_path)
    assert flow.GetNumberOfPoints() == mesh.num_nodes
    assert flow.GetPointData().GetArray("velocity") is not None

    view = VtkSurfaceView()
    qtbot.addWidget(view)
    view.set_flow_result(flow, surface.length_unit)
    assert view.flow_actor.GetVisibility()
