"""Portable project archives for restoring an edited studio session."""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from vtk import vtkPolyData, vtkXMLPolyDataReader, vtkXMLPolyDataWriter

from studio.model import (
    Boundary,
    BoundarySource,
    CfdBoundaryCondition,
    CfdBoundaryConditionKind,
    CfdSetup,
    GeometryRevision,
    SolverOption,
    SurfaceModel,
)


PROJECT_EXTENSION = ".femxstudio"
_FORMAT_NAME = "femx-studio-project"
_FORMAT_VERSION = 8
_MANIFEST_NAME = "manifest.json"
_SURFACE_NAME = "surface.vtp"


class ProjectFormatError(ValueError):
    """Raised when a project archive is missing or contains invalid data."""


@dataclass(frozen=True, slots=True)
class VolumeMeshReference:
    """External volume mesh and the options used to create it."""

    path: Path
    target_size: float | None = None
    geometry_revision_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "path", Path(self.path).expanduser().resolve())
        if self.target_size is not None and (
            not math.isfinite(self.target_size) or self.target_size <= 0.0
        ):
            raise ValueError("mesh target_size must be positive and finite")
        if self.geometry_revision_id is not None and not self.geometry_revision_id:
            raise ValueError("mesh geometry revision ID must not be empty")


@dataclass(frozen=True, slots=True)
class CfdResultViewState:
    """Persisted controls for reopening one CFD result visualization."""

    velocity_component: str = "magnitude"
    fixed_color_range: bool = False
    color_range_minimum: float = 0.0
    color_range_maximum: float = 1.0
    time_step_index: int | None = None
    slice_visible: bool = False
    slice_axis: str = "x"
    slice_position: float = 0.5
    slice_smoothing: bool = True
    slice_widget_visible: bool = True
    slice_context_visible: bool = True

    def __post_init__(self) -> None:
        if self.velocity_component not in {"magnitude", "x", "y", "z"}:
            raise ValueError("unsupported CFD velocity component")
        if (
            not math.isfinite(self.color_range_minimum)
            or not math.isfinite(self.color_range_maximum)
            or self.color_range_minimum >= self.color_range_maximum
        ):
            raise ValueError("CFD color range minimum must be below its maximum")
        if self.time_step_index is not None and (
            isinstance(self.time_step_index, bool) or self.time_step_index < 0
        ):
            raise ValueError("CFD time-step index must be nonnegative")
        if self.slice_axis not in {"x", "y", "z"}:
            raise ValueError("CFD slice axis must be one of: x, y, z")
        if (
            not math.isfinite(self.slice_position)
            or not 0.0 <= self.slice_position <= 1.0
        ):
            raise ValueError("CFD slice position must be between 0 and 1")


@dataclass(frozen=True, slots=True)
class CfdResultReference:
    """Completed CFD job or directly opened XDMF and its display state."""

    job_directory: Path | None
    result_directory: Path | None
    view: CfdResultViewState = field(default_factory=CfdResultViewState)
    flow_path: Path | None = None
    geometry_revision_id: str | None = None

    def __post_init__(self) -> None:
        if self.geometry_revision_id is not None and not self.geometry_revision_id:
            raise ValueError("CFD geometry revision ID must not be empty")
        if self.flow_path is not None:
            if self.job_directory is not None or self.result_directory is not None:
                raise ValueError("direct XDMF results cannot also reference a CFD job")
            object.__setattr__(
                self,
                "flow_path",
                Path(self.flow_path).expanduser().resolve(),
            )
            return
        if self.job_directory is None or self.result_directory is None:
            raise ValueError("completed CFD results require job and result directories")
        object.__setattr__(
            self,
            "job_directory",
            Path(self.job_directory).expanduser().resolve(),
        )
        object.__setattr__(
            self,
            "result_directory",
            Path(self.result_directory).expanduser().resolve(),
        )

    @property
    def resource_path(self) -> Path:
        """Return the external path used to restore this result."""

        if self.flow_path is not None:
            return self.flow_path
        assert self.result_directory is not None
        return self.result_directory


@dataclass(frozen=True, slots=True)
class ProjectData:
    """The persisted state needed to resume one editing session."""

    source_path: Path | None
    cfd_setup: CfdSetup
    geometry_history: tuple[GeometryRevision, ...]
    active_geometry_revision_id: str
    volume_mesh: VolumeMeshReference | None = None
    cfd_result: CfdResultReference | None = None

    @property
    def active_geometry_revision(self) -> GeometryRevision:
        """Return the revision selected when the project was saved."""

        return next(
            revision
            for revision in self.geometry_history
            if revision.revision_id == self.active_geometry_revision_id
        )

    @property
    def surface(self) -> SurfaceModel:
        return self.active_geometry_revision.surface

    @property
    def opening_sources(self) -> tuple[BoundarySource, ...]:
        return self.active_geometry_revision.opening_sources


def _stored_path(path: Path, project_path: Path) -> str:
    """Prefer a portable path relative to the project directory."""

    try:
        return Path(os.path.relpath(path, project_path.parent)).as_posix()
    except ValueError:
        return str(path)


def _resolved_path(value: object, project_path: Path, name: str) -> Path:
    if not isinstance(value, str) or not value:
        raise ProjectFormatError(f"project {name} path is invalid")
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = project_path.parent / path
    return path.resolve()


def _validated_geometry_history(
    geometry_history: tuple[GeometryRevision, ...],
    active_geometry_revision_id: str,
) -> tuple[tuple[GeometryRevision, ...], str]:
    """Validate the current linear Geometry history representation."""

    revisions = tuple(geometry_history)
    if not revisions:
        raise ValueError("geometry history must contain at least one revision")
    revision_ids = [revision.revision_id for revision in revisions]
    if len(revision_ids) != len(set(revision_ids)):
        raise ValueError("geometry revision IDs must be unique")
    if active_geometry_revision_id not in revision_ids:
        raise ValueError("active geometry revision is not present in history")
    if len({revision.surface.length_unit for revision in revisions}) != 1:
        raise ValueError("all geometry revisions must use the same length unit")
    return revisions, active_geometry_revision_id


def _geometry_archive_names(
    revisions: tuple[GeometryRevision, ...],
    active_revision_id: str,
) -> dict[str, str]:
    """Assign stable internal VTP paths without trusting project-provided IDs."""

    names: dict[str, str] = {}
    for index, revision in enumerate(revisions):
        if revision.revision_id == active_revision_id:
            names[revision.revision_id] = _SURFACE_NAME
        else:
            names[revision.revision_id] = f"geometry_history/{index:04d}.vtp"
    return names


def _manifest_for(
    project_path: Path,
    source_path: Path | None,
    cfd_setup: CfdSetup,
    geometry_history: tuple[GeometryRevision, ...],
    active_geometry_revision_id: str,
    geometry_archive_names: dict[str, str],
    volume_mesh: VolumeMeshReference | None,
    cfd_result: CfdResultReference | None,
) -> dict[str, object]:
    active_surface = next(
        revision.surface
        for revision in geometry_history
        if revision.revision_id == active_geometry_revision_id
    )
    return {
        "format": _FORMAT_NAME,
        "version": _FORMAT_VERSION,
        "source_path": str(source_path) if source_path is not None else None,
        "length_unit": active_surface.length_unit,
        "geometry_history": {
            "active_revision_id": active_geometry_revision_id,
            "revisions": [
                {
                    "revision_id": revision.revision_id,
                    "label": revision.label,
                    "operation": revision.operation,
                    "surface": geometry_archive_names[revision.revision_id],
                    "boundaries": _boundary_records(revision.surface),
                    "opening_sources": [
                        source.value for source in revision.opening_sources
                    ],
                }
                for revision in geometry_history
            ],
        },
        "volume_mesh": _volume_mesh_manifest(volume_mesh, project_path),
        "cfd_result": _cfd_result_manifest(cfd_result, project_path),
        "cfd_setup": {
            "density": cfd_setup.density,
            "dynamic_viscosity": cfd_setup.dynamic_viscosity,
            "time_step": cfd_setup.time_step,
            "end_time": cfd_setup.end_time,
            "solver_backend": cfd_setup.solver_backend,
            "mpi_processes": cfd_setup.mpi_processes,
            "petsc_options": [
                {"name": option.name, "value": option.value}
                for option in cfd_setup.petsc_options
            ],
            "resolve_options": [
                {"name": option.name, "value": option.value}
                for option in cfd_setup.resolve_options
            ],
            "boundary_conditions": [
                {
                    "boundary_id": condition.boundary_id,
                    "kind": condition.kind.value,
                    "value": condition.value,
                    "profile": condition.profile,
                }
                for condition in cfd_setup.boundary_conditions
            ],
        },
    }


def _boundary_records(surface: SurfaceModel) -> list[dict[str, object]]:
    return [
        {
            "boundary_id": boundary.boundary_id,
            "name": boundary.name,
            "source": boundary.source.value,
            "color": list(boundary.color),
        }
        for _, boundary in sorted(surface.boundaries.items())
    ]


def _volume_mesh_manifest(
    reference: VolumeMeshReference | None,
    project_path: Path,
) -> dict[str, object] | None:
    if reference is None:
        return None
    assert reference.geometry_revision_id is not None
    return {
        "path": _stored_path(reference.path, project_path),
        "target_size": reference.target_size,
        "geometry_revision_id": reference.geometry_revision_id,
    }


def _cfd_result_manifest(
    reference: CfdResultReference | None,
    project_path: Path,
) -> dict[str, object] | None:
    if reference is None:
        return None
    assert reference.geometry_revision_id is not None
    record: dict[str, object] = {
        "state": "complete",
        "geometry_revision_id": reference.geometry_revision_id,
        "view": {
            "velocity_component": reference.view.velocity_component,
            "fixed_color_range": reference.view.fixed_color_range,
            "color_range_minimum": reference.view.color_range_minimum,
            "color_range_maximum": reference.view.color_range_maximum,
            "time_step_index": reference.view.time_step_index,
            "slice_visible": reference.view.slice_visible,
            "slice_axis": reference.view.slice_axis,
            "slice_position": reference.view.slice_position,
            "slice_smoothing": reference.view.slice_smoothing,
            "slice_widget_visible": reference.view.slice_widget_visible,
            "slice_context_visible": reference.view.slice_context_visible,
        },
    }
    if reference.flow_path is not None:
        record.update(
            {
                "source": "xdmf",
                "flow_path": _stored_path(reference.flow_path, project_path),
            }
        )
        return record
    assert reference.job_directory is not None
    assert reference.result_directory is not None
    record.update(
        {
            "source": "job",
            "job_directory": _stored_path(reference.job_directory, project_path),
            "result_directory": _stored_path(
                reference.result_directory,
                project_path,
            ),
        }
    )
    return record


def save_project(
    path: str | Path,
    *,
    source_path: Path | None,
    cfd_setup: CfdSetup,
    geometry_history: tuple[GeometryRevision, ...],
    active_geometry_revision_id: str,
    volume_mesh: VolumeMeshReference | None = None,
    cfd_result: CfdResultReference | None = None,
) -> Path:
    """Atomically save the current edited surface and metadata as one archive."""

    destination = Path(path).expanduser().resolve()
    if not destination.parent.is_dir():
        raise FileNotFoundError(
            f"project directory does not exist: {destination.parent}"
        )
    revisions, active_revision_id = _validated_geometry_history(
        geometry_history,
        active_geometry_revision_id,
    )
    revisions_by_id = {revision.revision_id: revision for revision in revisions}
    if (
        volume_mesh is not None
        and volume_mesh.geometry_revision_id not in revisions_by_id
    ):
        raise ValueError("mesh geometry revision is not present in history")
    if (
        cfd_result is not None
        and cfd_result.geometry_revision_id not in revisions_by_id
    ):
        raise ValueError("CFD geometry revision is not present in history")
    active_revision = revisions_by_id[active_revision_id]
    surface = active_revision.surface
    surface.validate()
    geometry_archive_names = _geometry_archive_names(
        revisions,
        active_revision_id,
    )
    setup = cfd_setup.for_boundary_ids(surface.boundaries)
    manifest = _manifest_for(
        destination,
        source_path,
        setup,
        revisions,
        active_revision_id,
        geometry_archive_names,
        volume_mesh,
        cfd_result,
    )

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=destination.parent,
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        with tempfile.TemporaryDirectory(prefix="femx-studio-project-") as directory:
            temporary_directory = Path(directory)
            archived_paths: dict[str, Path] = {}
            for revision in revisions:
                archive_name = geometry_archive_names[revision.revision_id]
                if archive_name in archived_paths:
                    continue
                revision_path = temporary_directory / archive_name
                revision_path.parent.mkdir(parents=True, exist_ok=True)
                _write_poly_data(
                    revision_path,
                    revision.surface.poly_data,
                    f"geometry revision {revision.label}",
                )
                archived_paths[archive_name] = revision_path

            with zipfile.ZipFile(
                temporary_path,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
            ) as archive:
                archive.writestr(
                    _MANIFEST_NAME,
                    json.dumps(manifest, indent=2, sort_keys=True),
                )
                for archive_name, revision_path in archived_paths.items():
                    archive.write(revision_path, archive_name)
        os.replace(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)
    return destination


def _write_poly_data(path: Path, poly_data: vtkPolyData, label: str) -> None:
    writer = vtkXMLPolyDataWriter()
    writer.SetFileName(str(path))
    writer.SetInputData(poly_data)
    writer.SetDataModeToBinary()
    if writer.Write() != 1:
        raise OSError(f"VTK could not serialize the {label}")


def _read_manifest(archive: zipfile.ZipFile) -> dict[str, object]:
    try:
        manifest = json.loads(archive.read(_MANIFEST_NAME).decode("utf-8"))
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ProjectFormatError("project manifest is missing or invalid") from error
    if not isinstance(manifest, dict):
        raise ProjectFormatError("project manifest must be a JSON object")
    if manifest.get("format") != _FORMAT_NAME:
        raise ProjectFormatError("file is not a femx-studio project")
    if manifest.get("version") != _FORMAT_VERSION:
        raise ProjectFormatError(
            f"unsupported project version {manifest.get('version')!r}; "
            f"this release requires version {_FORMAT_VERSION}. "
            "Open the project with the Studio release that created it."
        )
    return manifest


def _read_boundaries(
    records: object,
    label: str = "project",
) -> dict[int, Boundary]:
    if not isinstance(records, list) or not records:
        raise ProjectFormatError(f"{label} contains no boundary metadata")
    boundaries: dict[int, Boundary] = {}
    try:
        for record in records:
            if not isinstance(record, dict):
                raise TypeError
            boundary = Boundary(
                boundary_id=record["boundary_id"],
                name=record["name"],
                source=BoundarySource(record["source"]),
                color=tuple(record["color"]),
            )
            if boundary.boundary_id in boundaries:
                raise ValueError("duplicate boundary ID")
            boundaries[boundary.boundary_id] = boundary
    except (KeyError, TypeError, ValueError) as error:
        raise ProjectFormatError(f"{label} boundary metadata is invalid") from error
    return boundaries


def _read_boundary_sources(
    records: object,
    label: str,
) -> tuple[BoundarySource, ...]:
    if not isinstance(records, list):
        raise ProjectFormatError(f"{label} metadata is invalid")
    try:
        return tuple(BoundarySource(record) for record in records)
    except (TypeError, ValueError) as error:
        raise ProjectFormatError(f"{label} metadata is invalid") from error


def _read_cfd_setup(manifest: dict[str, object]) -> CfdSetup:
    record = manifest.get("cfd_setup")
    if not isinstance(record, dict):
        raise ProjectFormatError("project CFD settings are missing or invalid")
    condition_records = record.get("boundary_conditions")
    if not isinstance(condition_records, list):
        raise ProjectFormatError("project CFD boundary conditions are invalid")

    def solver_options(key: str) -> tuple[SolverOption, ...]:
        values = record.get(key)
        if not isinstance(values, list):
            raise TypeError
        options: list[SolverOption] = []
        for option in values:
            if not isinstance(option, dict):
                raise TypeError
            options.append(SolverOption(option["name"], option["value"]))
        return tuple(options)

    try:
        conditions = tuple(
            CfdBoundaryCondition(
                boundary_id=condition["boundary_id"],
                kind=CfdBoundaryConditionKind(condition["kind"]),
                value=condition["value"],
                profile=condition["profile"],
            )
            for condition in condition_records
        )
        return CfdSetup(
            density=float(record["density"]),
            dynamic_viscosity=float(record["dynamic_viscosity"]),
            time_step=float(record["time_step"]),
            end_time=float(record["end_time"]),
            solver_backend=str(record["solver_backend"]),
            mpi_processes=record["mpi_processes"],
            petsc_options=solver_options("petsc_options"),
            resolve_options=solver_options("resolve_options"),
            boundary_conditions=conditions,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ProjectFormatError("project CFD settings are invalid") from error


def _read_volume_mesh(
    manifest: dict[str, object],
    project_path: Path,
) -> VolumeMeshReference | None:
    record = manifest.get("volume_mesh")
    if record is None:
        return None
    if not isinstance(record, dict):
        raise ProjectFormatError("project volume-mesh metadata is invalid")
    target_size = record.get("target_size")
    try:
        return VolumeMeshReference(
            path=_resolved_path(record.get("path"), project_path, "volume mesh"),
            target_size=(float(target_size) if target_size is not None else None),
            geometry_revision_id=str(record["geometry_revision_id"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ProjectFormatError("project volume-mesh metadata is invalid") from error


def _read_cfd_result(
    manifest: dict[str, object],
    project_path: Path,
) -> CfdResultReference | None:
    record = manifest.get("cfd_result")
    if record is None:
        return None
    if not isinstance(record, dict) or record.get("state") != "complete":
        raise ProjectFormatError("project CFD-result metadata is invalid")
    view = record.get("view")
    if not isinstance(view, dict):
        raise ProjectFormatError("project CFD-result view metadata is invalid")
    try:
        source = record["source"]
        if source == "xdmf":
            job_directory = None
            result_directory = None
            flow_path = _resolved_path(
                record.get("flow_path"),
                project_path,
                "CFD XDMF result",
            )
        elif source == "job":
            job_directory = _resolved_path(
                record.get("job_directory"),
                project_path,
                "CFD job",
            )
            result_directory = _resolved_path(
                record.get("result_directory"),
                project_path,
                "CFD result",
            )
            flow_path = None
        else:
            raise ValueError("unsupported CFD result source")
        return CfdResultReference(
            job_directory=job_directory,
            result_directory=result_directory,
            view=CfdResultViewState(
                velocity_component=str(view["velocity_component"]),
                fixed_color_range=bool(view["fixed_color_range"]),
                color_range_minimum=float(view["color_range_minimum"]),
                color_range_maximum=float(view["color_range_maximum"]),
                time_step_index=(
                    int(view["time_step_index"])
                    if view["time_step_index"] is not None
                    else None
                ),
                slice_visible=bool(view["slice_visible"]),
                slice_axis=str(view["slice_axis"]),
                slice_position=float(view["slice_position"]),
                slice_smoothing=bool(view["slice_smoothing"]),
                slice_widget_visible=bool(view["slice_widget_visible"]),
                slice_context_visible=bool(view["slice_context_visible"]),
            ),
            flow_path=flow_path,
            geometry_revision_id=str(record["geometry_revision_id"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ProjectFormatError("project CFD-result metadata is invalid") from error


def _read_archived_poly_data(
    archive: zipfile.ZipFile,
    archive_name: str,
    directory: Path,
    label: str,
) -> vtkPolyData:
    archive_path = PurePosixPath(archive_name)
    if archive_path.is_absolute() or ".." in archive_path.parts:
        raise ProjectFormatError(f"{label} path is invalid")
    path = directory / archive_name
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with archive.open(archive_name) as source, path.open("wb") as destination:
            shutil.copyfileobj(source, destination)
    except KeyError as error:
        raise ProjectFormatError(f"{label} is missing") from error

    reader = vtkXMLPolyDataReader()
    reader.SetFileName(str(path))
    reader.Update()
    poly_data = vtkPolyData()
    poly_data.DeepCopy(reader.GetOutput())
    return poly_data


def _read_geometry_history(
    manifest: dict[str, object],
    archive: zipfile.ZipFile,
    directory: Path,
    length_unit: str,
) -> tuple[tuple[GeometryRevision, ...], str]:
    record = manifest.get("geometry_history")
    if not isinstance(record, dict):
        raise ProjectFormatError("project geometry history is missing or invalid")
    revision_records = record.get("revisions")
    active_revision_id = record.get("active_revision_id")
    if (
        not isinstance(revision_records, list)
        or not revision_records
        or not isinstance(active_revision_id, str)
        or not active_revision_id
    ):
        raise ProjectFormatError("project geometry history is invalid")

    revisions: list[GeometryRevision] = []
    try:
        for index, revision_record in enumerate(revision_records):
            if not isinstance(revision_record, dict):
                raise TypeError
            revision_id = revision_record["revision_id"]
            label = revision_record["label"]
            operation = revision_record["operation"]
            archive_name = revision_record["surface"]
            if not all(
                isinstance(value, str) and value
                for value in (revision_id, label, operation, archive_name)
            ):
                raise TypeError
            poly_data = _read_archived_poly_data(
                archive,
                archive_name,
                directory,
                f"geometry revision {index}",
            )
            revisions.append(
                GeometryRevision(
                    revision_id=revision_id,
                    label=label,
                    operation=operation,
                    surface=SurfaceModel(
                        poly_data=poly_data,
                        boundaries=_read_boundaries(
                            revision_record.get("boundaries"),
                            f"geometry revision {index}",
                        ),
                        length_unit=length_unit,
                    ),
                    opening_sources=_read_boundary_sources(
                        revision_record.get("opening_sources"),
                        f"geometry revision {index} opening",
                    ),
                )
            )
    except (KeyError, TypeError, ValueError) as error:
        raise ProjectFormatError("project geometry history is invalid") from error

    revision_ids = [revision.revision_id for revision in revisions]
    if len(revision_ids) != len(set(revision_ids)):
        raise ProjectFormatError("project geometry revision IDs are not unique")
    if active_revision_id not in revision_ids:
        raise ProjectFormatError("active project geometry revision is missing")
    return tuple(revisions), active_revision_id


def load_project(path: str | Path) -> ProjectData:
    """Load and validate a project archive without mutating the active session."""

    project_path = Path(path).expanduser().resolve()
    try:
        with zipfile.ZipFile(project_path, mode="r") as archive:
            manifest = _read_manifest(archive)
            length_unit = manifest.get("length_unit")
            if not isinstance(length_unit, str):
                raise ProjectFormatError("project length unit is invalid")
            with tempfile.TemporaryDirectory(
                prefix="femx-studio-project-"
            ) as directory:
                extraction_directory = Path(directory)
                geometry_history, active_revision_id = _read_geometry_history(
                    manifest,
                    archive,
                    extraction_directory,
                    length_unit,
                )
    except (OSError, zipfile.BadZipFile) as error:
        raise ProjectFormatError("could not read the project archive") from error

    source_value = manifest.get("source_path")
    if source_value is not None and not isinstance(source_value, str):
        raise ProjectFormatError("project source path is invalid")
    active_revision = next(
        revision
        for revision in geometry_history
        if revision.revision_id == active_revision_id
    )
    surface = active_revision.surface
    volume_mesh = _read_volume_mesh(manifest, project_path)
    cfd_result = _read_cfd_result(manifest, project_path)
    revision_ids = {revision.revision_id for revision in geometry_history}
    if (
        volume_mesh is not None
        and volume_mesh.geometry_revision_id not in revision_ids
    ):
        raise ProjectFormatError("mesh geometry revision is missing")
    if (
        cfd_result is not None
        and cfd_result.geometry_revision_id not in revision_ids
    ):
        raise ProjectFormatError("CFD geometry revision is missing")
    return ProjectData(
        source_path=Path(source_value) if source_value is not None else None,
        cfd_setup=_read_cfd_setup(manifest).for_boundary_ids(surface.boundaries),
        geometry_history=geometry_history,
        active_geometry_revision_id=active_revision_id,
        volume_mesh=volume_mesh,
        cfd_result=cfd_result,
    )
