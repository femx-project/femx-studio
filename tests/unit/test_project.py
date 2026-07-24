import json
import zipfile
from pathlib import Path

from studio.model import (
    BoundarySource,
    CfdBoundaryConditionKind,
    CfdSetup,
    SolverOption,
)
from studio.project import load_project, save_project
from tests.helpers import capped_cylinder_surface


def test_loads_version_one_boundary_types_as_cfd_assignments(
    tmp_path: Path,
) -> None:
    current_path = tmp_path / "current.femxstudio"
    legacy_path = tmp_path / "legacy.femxstudio"
    save_project(current_path, capped_cylinder_surface(), None, ())

    with zipfile.ZipFile(current_path) as current:
        manifest = json.loads(current.read("manifest.json"))
        surface = current.read("surface.vtp")
    manifest["version"] = 1
    manifest.pop("cfd_setup")
    legacy_kinds = {0: "wall", 1: "inlet", 2: "outlet"}
    for boundary in manifest["boundaries"]:
        boundary["kind"] = legacy_kinds[boundary["boundary_id"]]
        if boundary["boundary_id"] == 0:
            boundary["source"] = "wall"
    with zipfile.ZipFile(legacy_path, "w", zipfile.ZIP_DEFLATED) as legacy:
        legacy.writestr("manifest.json", json.dumps(manifest))
        legacy.writestr("surface.vtp", surface)

    project = load_project(legacy_path)
    conditions = project.cfd_setup.conditions_by_id()

    assert project.surface.boundaries[0].source is BoundarySource.IMPORTED_SURFACE
    assert conditions[0].kind is CfdBoundaryConditionKind.NO_SLIP
    assert conditions[1].kind is CfdBoundaryConditionKind.VELOCITY_INLET
    assert conditions[2].kind is CfdBoundaryConditionKind.PRESSURE


def test_round_trips_named_solver_options(tmp_path: Path) -> None:
    project_path = tmp_path / "solver-options.femxstudio"
    setup = CfdSetup(
        solver_backend="resolve-cuda",
        resolve_options=(
            SolverOption("solve", "gmres"),
            SolverOption("restart", "80"),
        ),
    )

    save_project(
        project_path,
        capped_cylinder_surface(),
        None,
        (),
        setup,
    )
    restored = load_project(project_path)

    assert restored.cfd_setup.solver_backend == "resolve-cuda"
    assert restored.cfd_setup.resolve_options == setup.resolve_options
