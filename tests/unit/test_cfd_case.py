import json
from dataclasses import replace
from pathlib import Path

import pytest

from studio.integration import (
    build_forward_case,
    is_cfd_job_directory,
    next_cfd_job_directory,
    write_cfd_job,
)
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

    assert case["format"] == "femx-cfd-forward"
    assert case["version"] == 3
    assert case["output"] == {"directory": "result", "every": 1}
    assert case["mesh"] == {"path": "mesh.msh", "length_unit": "mm"}
    assert case["boundary_conditions"] == [
        {
            "boundary": "vessel_surface",
            "kind": "velocity",
            "source": "analytic",
            "value": [0.0, 0.0, 0.0],
        },
        {
            "boundary": "main_inlet",
            "kind": "velocity",
            "source": "analytic",
            "normal": "auto",
            "profile": {"kind": "poisson", "peak": 0.2},
            "waveform": {"kind": "uniform", "value": 1.0},
        },
        {
            "boundary": "distal_outlet",
            "kind": "pressure",
            "source": "analytic",
            "value": 0.0,
        },
    ]
    assert case["solver"] == {
        "platform": "cpu",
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
        "platform": "cuda",
        "backend": "resolve",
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
    inlet = next(
        condition for condition in case["boundary_conditions"] if "profile" in condition
    )
    assert inlet["profile"] == {"kind": "uniform", "value": 0.2}

    with pytest.raises(FileExistsError, match="not empty"):
        write_cfd_job(job.directory, surface, mesh, _setup())

    assert is_cfd_job_directory(job.directory)
    old_result = job.result_path / "old.txt"
    old_result.parent.mkdir()
    old_result.write_text("old result\n", encoding="utf-8")

    replacement = write_cfd_job(
        job.directory,
        surface,
        mesh,
        _setup(),
        replace_existing=True,
    )

    assert replacement.directory == job.directory
    assert not old_result.exists()
    assert is_cfd_job_directory(replacement.directory)


def test_numbers_new_job_directories_and_refuses_unknown_replacement(
    tmp_path: Path,
) -> None:
    run = tmp_path / "run"
    run.mkdir()
    (run / "notes.txt").write_text("user data\n", encoding="utf-8")
    run_2 = tmp_path / "run-2"
    run_2.mkdir()
    (run_2 / "notes.txt").write_text("another run\n", encoding="utf-8")

    assert next_cfd_job_directory(run) == tmp_path / "run-3"
    assert not is_cfd_job_directory(run)

    surface = capped_cylinder_surface()
    with pytest.raises(FileExistsError, match="not a recognized"):
        write_cfd_job(
            run,
            surface,
            _mesh(tmp_path, surface),
            _setup(),
            replace_existing=True,
        )

    assert (run / "notes.txt").read_text(encoding="utf-8") == "user data\n"


def test_options_require_integral_time_steps() -> None:
    setup = CfdSetup(time_step=0.03, end_time=0.1)

    assert "integer multiple" in setup.validation_error(())
