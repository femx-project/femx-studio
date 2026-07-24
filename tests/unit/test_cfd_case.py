import json
from dataclasses import replace
from pathlib import Path

import pytest

from studio.integration import build_forward_case, write_cfd_job
from studio.meshing import GmshMeshSummary
from studio.model import (
    CfdBoundaryCondition,
    CfdBoundaryConditionKind,
    CfdSetup,
    SolverOption,
    SurfaceModel,
)
from tests.helpers import capped_cylinder_surface


def _mesh(tmp_path: Path, surface: SurfaceModel) -> GmshMeshSummary:
    path = tmp_path / "generated.msh"
    path.write_text("mesh data\n", encoding="utf-8")
    names = [boundary.name for boundary in surface.boundaries.values()]
    return GmshMeshSummary(
        output_path=path,
        num_nodes=10,
        num_tetrahedra=4,
        boundary_element_counts={name: 2 for name in names},
        boundary_physical_tags={
            name: index for index, name in enumerate(names, start=1)
        },
        volume_physical_tag=1,
        log=(),
    )


def _setup(*, profile: str = "poisson") -> CfdSetup:
    return CfdSetup(
        boundary_conditions=(
            CfdBoundaryCondition(0, CfdBoundaryConditionKind.VELOCITY_INLET),
            CfdBoundaryCondition(
                1,
                CfdBoundaryConditionKind.VELOCITY_INLET,
                value=0.2,
                profile=profile,
            ),
            CfdBoundaryCondition(2, CfdBoundaryConditionKind.PRESSURE),
        )
    )


def test_builds_forward_case_from_tag_assignments(tmp_path: Path) -> None:
    original = capped_cylinder_surface()
    tag_names = {
        0: "vessel_surface",
        1: "main_inlet",
        2: "distal_outlet",
    }
    surface = SurfaceModel(
        original.poly_data,
        {
            boundary_id: replace(boundary, name=tag_names[boundary_id])
            for boundary_id, boundary in original.boundaries.items()
        },
        length_unit="mm",
    )

    case = build_forward_case(surface, _mesh(tmp_path, surface), _setup())

    assert case["mesh"] == {"path": "mesh.msh", "length_unit": "mm"}
    assert case["inlet"]["boundary"] == "main_inlet"
    assert case["inlet"]["profile"] == {"kind": "poisson", "peak": 0.2}
    assert case["boundary_conditions"] == [
        {"boundary": "vessel_surface", "kind": "no_slip"},
        {"boundary": "distal_outlet", "kind": "pressure", "value": 0.0},
    ]
    assert case["solver"] == {
        "backend": "petsc",
        "petsc_options": (
            "-ksp_type fgmres -pc_type bjacobi -sub_pc_type ilu "
            "-ksp_rtol 1e-8"
        ),
    }


def test_builds_resolve_gpu_case_with_named_options(tmp_path: Path) -> None:
    surface = capped_cylinder_surface()
    setup = replace(
        _setup(),
        solver_backend="resolve-cuda",
        resolve_options=(
            SolverOption("solve", "fgmres"),
            SolverOption("max_its", "2500"),
            SolverOption("rtol", "1e-9"),
            SolverOption("flexible", "true"),
        ),
    )

    case = build_forward_case(surface, _mesh(tmp_path, surface), setup)

    assert case["solver"] == {
        "backend": "resolve-cuda",
        "options": {
            "solve": "fgmres",
            "max_its": 2500,
            "rtol": 1.0e-9,
            "flexible": True,
        },
    }


def test_rejects_unassigned_boundary(tmp_path: Path) -> None:
    surface = capped_cylinder_surface()
    setup = CfdSetup(
        boundary_conditions=(
            CfdBoundaryCondition(0, CfdBoundaryConditionKind.NO_SLIP),
            CfdBoundaryCondition(
                1,
                CfdBoundaryConditionKind.VELOCITY_INLET,
                value=0.2,
            ),
            CfdBoundaryCondition(2),
        )
    )

    with pytest.raises(ValueError, match="every boundary"):
        build_forward_case(surface, _mesh(tmp_path, surface), setup)


def test_rejects_case_without_a_positive_velocity_boundary(
    tmp_path: Path,
) -> None:
    surface = capped_cylinder_surface()
    setup = CfdSetup(
        boundary_conditions=(
            CfdBoundaryCondition(0, CfdBoundaryConditionKind.NO_SLIP),
            CfdBoundaryCondition(
                1,
                CfdBoundaryConditionKind.VELOCITY_INLET,
                value=0.0,
            ),
            CfdBoundaryCondition(2, CfdBoundaryConditionKind.PRESSURE),
        )
    )

    assert setup.boundary_conditions[1].value == 0.0
    with pytest.raises(ValueError, match="positive velocity"):
        build_forward_case(surface, _mesh(tmp_path, surface), setup)


def test_rejects_stale_boundary_names(tmp_path: Path) -> None:
    surface = capped_cylinder_surface()
    mesh = _mesh(tmp_path, surface)
    mesh = replace(
        mesh,
        boundary_physical_tags={"old_wall": 1, "inlet": 2, "outlet": 3},
    )

    with pytest.raises(ValueError, match="stale"):
        build_forward_case(surface, mesh, _setup())


def test_writes_portable_job_without_overwriting(tmp_path: Path) -> None:
    surface = capped_cylinder_surface()
    mesh = _mesh(tmp_path, surface)
    job = write_cfd_job(
        tmp_path / "job",
        surface,
        mesh,
        _setup(profile="uniform"),
    )

    assert job.mesh_path.read_text() == "mesh data\n"
    case = json.loads(job.case_path.read_text())
    assert case["mesh"]["path"] == "mesh.msh"
    assert case["inlet"]["profile"] == {"kind": "uniform", "value": 0.2}

    with pytest.raises(FileExistsError, match="not empty"):
        write_cfd_job(job.directory, surface, mesh, _setup())


def test_options_require_integral_time_steps() -> None:
    setup = CfdSetup(time_step=0.03, end_time=0.1)

    assert "integer multiple" in setup.validation_error(())
