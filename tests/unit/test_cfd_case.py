import json
from dataclasses import replace
from pathlib import Path

import pytest

from studio.integration import CfdCaseOptions, build_forward_case, write_cfd_job
from studio.meshing import GmshMeshSummary
from studio.model import Boundary, BoundarySource, BoundaryType, SurfaceModel
from tests.helpers import capped_cylinder_surface


def _mesh(tmp_path: Path,
          surface: SurfaceModel
    ) -> GmshMeshSummary:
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


def test_builds_forward_case_from_boundary_types(tmp_path: Path) -> None:
    original = capped_cylinder_surface()
    surface = SurfaceModel(
        original.poly_data,
        original.boundaries,
        length_unit="mm",
    )

    case = build_forward_case(surface, _mesh(tmp_path, surface), CfdCaseOptions())

    assert case["mesh"] == {"path": "mesh.msh", "length_unit": "mm"}
    assert case["inlet"]["boundary"] == "inlet"
    assert case["inlet"]["profile"] == {"kind": "poisson", "peak": 0.2}
    assert case["boundary_conditions"] == [
        {"boundary": "wall", "kind": "no_slip"},
        {"boundary": "outlet", "kind": "pressure", "value": 0.0},
    ]


def test_rejects_unclassified_boundary(tmp_path: Path) -> None:
    original = capped_cylinder_surface()
    boundaries = dict(original.boundaries)
    outlet = boundaries[2]
    boundaries[2] = Boundary(
        outlet.boundary_id,
        outlet.name,
        BoundaryType.OTHER,
        BoundarySource.SYNTHETIC,
    )
    surface = SurfaceModel(original.poly_data, boundaries)

    with pytest.raises(ValueError, match="marked other"):
        build_forward_case(surface, _mesh(tmp_path, surface), CfdCaseOptions())


def test_rejects_stale_boundary_names(tmp_path: Path) -> None:
    surface = capped_cylinder_surface()
    mesh = _mesh(tmp_path, surface)
    mesh = replace(
        mesh,
        boundary_physical_tags={"old_wall": 1, "inlet": 2, "outlet": 3},
    )

    with pytest.raises(ValueError, match="stale"):
        build_forward_case(surface, mesh, CfdCaseOptions())


def test_writes_portable_job_without_overwriting(tmp_path: Path) -> None:
    surface = capped_cylinder_surface()
    mesh = _mesh(tmp_path, surface)
    job = write_cfd_job(
        tmp_path / "job",
        surface,
        mesh,
        CfdCaseOptions(inlet_profile="uniform"),
    )

    assert job.mesh_path.read_text() == "mesh data\n"
    case = json.loads(job.case_path.read_text())
    assert case["mesh"]["path"] == "mesh.msh"
    assert case["inlet"]["profile"] == {"kind": "uniform", "value": 0.2}

    with pytest.raises(FileExistsError, match="not empty"):
        write_cfd_job(job.directory, surface, mesh, CfdCaseOptions())


def test_options_require_integral_time_steps() -> None:
    with pytest.raises(ValueError, match="integer multiple"):
        CfdCaseOptions(time_step=0.03, end_time=0.1)
