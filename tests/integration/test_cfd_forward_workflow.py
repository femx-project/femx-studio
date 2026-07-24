import os
from pathlib import Path

import pytest

from studio.gui.vtk_view import VtkSurfaceView
from studio.integration import (
    CfdFlowSeries,
    CfdJob,
    CfdJobState,
    CfdRuntimeLocator,
    load_cfd_result,
    read_final_flow,
    write_cfd_job,
)
from studio.meshing import MeshOptions, generate_mesh, load_gmsh_mesh
from studio.model import (
    CfdBoundaryCondition,
    CfdBoundaryConditionKind,
    CfdSetup,
)
from tests.helpers import capped_cylinder_surface


@pytest.mark.skipif(
    not os.environ.get("FEMX_CFD_RUNTIME"),
    reason="set FEMX_CFD_RUNTIME for the cross-project CFD test",
)
def test_studio_mesh_runs_through_installed_femx_forward(qtbot, tmp_path: Path) -> None:
    runtime = CfdRuntimeLocator(
        application_directory=tmp_path / "application"
    ).resolve()
    source_surface = capped_cylinder_surface(
        resolution=12,
        radius=0.002,
        length=0.008,
    )
    generate_mesh(
        source_surface,
        tmp_path / "generated.msh",
        MeshOptions(target_size=0.0015),
    )
    imported = load_gmsh_mesh(tmp_path / "generated.msh", "m")
    surface = imported.surface
    mesh = imported.summary
    setup = CfdSetup(
        density=1050.0,
        dynamic_viscosity=0.0035,
        time_step=0.001,
        end_time=0.001,
        solver_backend="petsc",
        mpi_processes=2,
        boundary_conditions=(
            CfdBoundaryCondition(1, CfdBoundaryConditionKind.VELOCITY_INLET),
            CfdBoundaryCondition(
                2,
                CfdBoundaryConditionKind.VELOCITY_INLET,
                value=0.01,
            ),
            CfdBoundaryCondition(3, CfdBoundaryConditionKind.PRESSURE),
        ),
    )
    files = write_cfd_job(
        tmp_path / "job",
        surface,
        mesh,
        setup,
    )
    job = CfdJob(runtime.command(setup.mpi_processes))
    messages: list[str] = []
    job.message_received.connect(messages.append)

    job.start(files.case_path, files.result_path)
    qtbot.waitUntil(lambda: not job.is_active, timeout=60000)

    assert job.state == CfdJobState.COMPLETED, "\n".join(messages)
    result = load_cfd_result(files.result_path)
    flow = read_final_flow(result.flow_path)
    assert flow.GetNumberOfPoints() == mesh.num_nodes
    assert flow.GetPointData().GetArray("velocity") is not None
    series = CfdFlowSeries(result.flow_path)
    assert series.times[0] == 0.0
    assert series.times[-1] == pytest.approx(setup.end_time)

    view = VtkSurfaceView()
    qtbot.addWidget(view)
    view.set_flow_result(flow, surface.length_unit)
    assert view.flow_actor.GetVisibility()
