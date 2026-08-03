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
_FORMAT_VERSION = 7
_SUPPORTED_FORMAT_VERSIONS = frozenset({1, 2, 3, 4, 5, 6, _FORMAT_VERSION})
_MANIFEST_NAME = "manifest.json"
_SURFACE_NAME = "surface.vtp"
_SOURCE_SURFACE_NAME = "source_surface.vtp"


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

    surface: SurfaceModel
    source_path: Path | None
    opening_sources: tuple[BoundarySource, ...]
    cfd_setup: CfdSetup
    geometry_history: tuple[GeometryRevision, ...] = ()
    active_geometry_revision_id: str | None = None
    source_surface: SurfaceModel | None = None
    surface_is_source: bool = False
    volume_mesh: VolumeMeshReference | None = None
    cfd_result: CfdResultReference | None = None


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


def _normalized_geometry_history(
    surface: SurfaceModel,
    opening_sources: tuple[BoundarySource, ...],
    source_surface: SurfaceModel | None,
    surface_is_source: bool,
    geometry_history: tuple[GeometryRevision, ...] | None,
    active_geometry_revision_id: str | None,
) -> tuple[tuple[GeometryRevision, ...], str]:
    """Return one valid linear history, including compatibility callers."""

    if geometry_history:
        revisions = tuple(geometry_history)
        revision_ids = [revision.revision_id for revision in revisions]
        if len(revision_ids) != len(set(revision_ids)):
            raise ValueError("geometry revision IDs must be unique")
        active_id = active_geometry_revision_id or revision_ids[-1]
        if active_id not in revision_ids:
            raise ValueError("active geometry revision is not present in history")
        length_units = {revision.surface.length_unit for revision in revisions}
        if length_units != {surface.length_unit}:
            raise ValueError("all geometry revisions must use the current length unit")
        return revisions, active_id

    if source_surface is None:
        revision = GeometryRevision(
            revision_id="geometry-0000",
            label="Source",
            operation="source",
            surface=surface,
            opening_sources=opening_sources,
        )
        return (revision,), revision.revision_id

    source_revision = GeometryRevision(
        revision_id="geometry-0000",
        label="Source",
        operation="source",
        surface=source_surface,
        opening_sources=(opening_sources if surface_is_source else ()),
    )
    if surface_is_source:
        return (source_revision,), source_revision.revision_id
    current_revision = GeometryRevision(
        revision_id="geometry-0001",
        label="Current",
        operation="legacy_current",
        surface=surface,
        opening_sources=opening_sources,
    )
    return (source_revision, current_revision), current_revision.revision_id


def _geometry_archive_names(
    revisions: tuple[GeometryRevision, ...],
    active_revision_id: str,
) -> dict[str, str]:
    """Assign stable internal VTP paths without trusting project-provided IDs."""

    names: dict[str, str] = {}
    source_assigned = False
    for index, revision in enumerate(revisions):
        if revision.revision_id == active_revision_id:
            names[revision.revision_id] = _SURFACE_NAME
        elif revision.operation == "source" and not source_assigned:
            names[revision.revision_id] = _SOURCE_SURFACE_NAME
            source_assigned = True
        else:
            names[revision.revision_id] = f"geometry_history/{index:04d}.vtp"
    return names


def _manifest_for(
    project_path: Path,
    surface: SurfaceModel,
    source_path: Path | None,
    opening_sources: tuple[BoundarySource, ...],
    cfd_setup: CfdSetup,
    geometry_history: tuple[GeometryRevision, ...],
    active_geometry_revision_id: str,
    geometry_archive_names: dict[str, str],
    volume_mesh: VolumeMeshReference | None,
    cfd_result: CfdResultReference | None,
) -> dict[str, object]:
    return {
        "format": _FORMAT_NAME,
        "version": _FORMAT_VERSION,
        "source_path": str(source_path) if source_path is not None else None,
        "length_unit": surface.length_unit,
        "boundaries": _boundary_records(surface),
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
        "opening_sources": [source.value for source in opening_sources],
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
    record: dict[str, object] = {
        "path": _stored_path(reference.path, project_path),
        "target_size": reference.target_size,
    }
    if reference.geometry_revision_id is not None:
        record["geometry_revision_id"] = reference.geometry_revision_id
    return record


def _cfd_result_manifest(
    reference: CfdResultReference | None,
    project_path: Path,
) -> dict[str, object] | None:
    if reference is None:
        return None
    record: dict[str, object] = {
        "state": "complete",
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
    if reference.geometry_revision_id is not None:
        record["geometry_revision_id"] = reference.geometry_revision_id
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
    surface: SurfaceModel,
    source_path: Path | None,
    opening_sources: tuple[BoundarySource, ...],
    cfd_setup: CfdSetup | None = None,
    *,
    source_surface: SurfaceModel | None = None,
    surface_is_source: bool = False,
    geometry_history: tuple[GeometryRevision, ...] | None = None,
    active_geometry_revision_id: str | None = None,
    volume_mesh: VolumeMeshReference | None = None,
    cfd_result: CfdResultReference | None = None,
) -> Path:
    """Atomically save the current edited surface and metadata as one archive."""

    destination = Path(path).expanduser().resolve()
    if not destination.parent.is_dir():
        raise FileNotFoundError(
            f"project directory does not exist: {destination.parent}"
        )
    surface.validate()
    revisions, active_revision_id = _normalized_geometry_history(
        surface,
        opening_sources,
        source_surface,
        surface_is_source,
        geometry_history,
        active_geometry_revision_id,
    )
    revisions_by_id = {revision.revision_id: revision for revision in revisions}
    if (
        volume_mesh is not None
        and volume_mesh.geometry_revision_id is not None
        and volume_mesh.geometry_revision_id not in revisions_by_id
    ):
        raise ValueError("mesh geometry revision is not present in history")
    if (
        cfd_result is not None
        and cfd_result.geometry_revision_id is not None
        and cfd_result.geometry_revision_id not in revisions_by_id
    ):
        raise ValueError("CFD geometry revision is not present in history")
    active_revision = revisions_by_id[active_revision_id]
    surface = active_revision.surface
    opening_sources = active_revision.opening_sources
    geometry_archive_names = _geometry_archive_names(
        revisions,
        active_revision_id,
    )
    setup = (cfd_setup or CfdSetup()).for_boundary_ids(surface.boundaries)
    manifest = _manifest_for(
        destination,
        surface,
        source_path,
        opening_sources,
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
    if manifest.get("version") not in _SUPPORTED_FORMAT_VERSIONS:
        raise ProjectFormatError(
            f"unsupported project version: {manifest.get('version')!r}"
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
            source_value = record["source"]
            if source_value == "wall":
                source_value = BoundarySource.IMPORTED_SURFACE.value
            boundary = Boundary(
                boundary_id=record["boundary_id"],
                name=record["name"],
                source=BoundarySource(source_value),
                color=tuple(record["color"]),
            )
            if boundary.boundary_id in boundaries:
                raise ValueError("duplicate boundary ID")
            boundaries[boundary.boundary_id] = boundary
    except (KeyError, TypeError, ValueError) as error:
        raise ProjectFormatError(f"{label} boundary metadata is invalid") from error
    return boundaries


def _read_opening_sources(
    manifest: dict[str, object],
) -> tuple[BoundarySource, ...]:
    return _read_boundary_sources(
        manifest.get("opening_sources"),
        "project opening",
    )


def _read_boundary_sources(
    records: object,
    label: str,
) -> tuple[BoundarySource, ...]:
    if not isinstance(records, list):
        raise ProjectFormatError(f"{label} metadata is invalid")
    try:
        return tuple(BoundarySource(record) for record in records)
    except ValueError as error:
        raise ProjectFormatError(f"{label} metadata is invalid") from error


def _legacy_cfd_setup(manifest: dict[str, object]) -> CfdSetup:
    records = manifest.get("boundaries")
    if not isinstance(records, list):
        raise ProjectFormatError("project contains no boundary metadata")
    kind_mapping = {
        "inlet": CfdBoundaryConditionKind.VELOCITY_INLET,
        "outlet": CfdBoundaryConditionKind.PRESSURE,
        "wall": CfdBoundaryConditionKind.NO_SLIP,
        "other": CfdBoundaryConditionKind.UNASSIGNED,
    }
    try:
        conditions = tuple(
            CfdBoundaryCondition(
                boundary_id=record["boundary_id"],
                kind=kind_mapping[record.get("kind", "other")],
                value=(0.2 if record.get("kind") == "inlet" else 0.0),
            )
            for record in records
            if isinstance(record, dict)
        )
        return CfdSetup(boundary_conditions=conditions)
    except (KeyError, TypeError, ValueError) as error:
        raise ProjectFormatError("legacy CFD settings are invalid") from error


def _read_cfd_setup(manifest: dict[str, object]) -> CfdSetup:
    if manifest.get("version") == 1:
        return _legacy_cfd_setup(manifest)
    record = manifest.get("cfd_setup")
    if not isinstance(record, dict):
        raise ProjectFormatError("project CFD settings are missing or invalid")
    condition_records = record.get("boundary_conditions")
    if not isinstance(condition_records, list):
        raise ProjectFormatError("project CFD boundary conditions are invalid")

    def solver_options(key: str, fallback) -> str | tuple[SolverOption, ...]:
        values = record.get(key, fallback)
        if isinstance(values, str):
            return values
        if isinstance(values, tuple) and all(
            isinstance(option, SolverOption) for option in values
        ):
            return values
        if not isinstance(values, list):
            raise TypeError
        return tuple(
            SolverOption(option["name"], option.get("value", ""))
            for option in values
            if isinstance(option, dict)
        )

    try:
        conditions = tuple(
            CfdBoundaryCondition(
                boundary_id=condition["boundary_id"],
                kind=CfdBoundaryConditionKind(condition["kind"]),
                value=condition.get("value", 0.0),
                profile=condition.get("profile", "poisson"),
            )
            for condition in condition_records
            if isinstance(condition, dict)
        )
        defaults = CfdSetup()
        return CfdSetup(
            density=float(record["density"]),
            dynamic_viscosity=float(record["dynamic_viscosity"]),
            time_step=float(record["time_step"]),
            end_time=float(record["end_time"]),
            solver_backend=str(record["solver_backend"]),
            mpi_processes=record.get("mpi_processes", 1),
            petsc_options=solver_options(
                "petsc_options",
                defaults.petsc_options,
            ),
            resolve_options=solver_options(
                "resolve_options",
                defaults.resolve_options,
            ),
            boundary_conditions=conditions,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ProjectFormatError("project CFD settings are invalid") from error


def _read_volume_mesh(
    manifest: dict[str, object],
    project_path: Path,
) -> VolumeMeshReference | None:
    record = manifest.get("volume_mesh")
    if record is None or manifest.get("version") in {1, 2, 3}:
        return None
    if not isinstance(record, dict):
        raise ProjectFormatError("project volume-mesh metadata is invalid")
    target_size = record.get("target_size")
    try:
        return VolumeMeshReference(
            path=_resolved_path(record.get("path"), project_path, "volume mesh"),
            target_size=(float(target_size) if target_size is not None else None),
            geometry_revision_id=(
                str(record["geometry_revision_id"])
                if record.get("geometry_revision_id") is not None
                else None
            ),
        )
    except (TypeError, ValueError) as error:
        raise ProjectFormatError("project volume-mesh metadata is invalid") from error


def _read_cfd_result(
    manifest: dict[str, object],
    project_path: Path,
) -> CfdResultReference | None:
    record = manifest.get("cfd_result")
    if record is None or manifest.get("version") in {1, 2, 3}:
        return None
    if not isinstance(record, dict) or record.get("state") != "complete":
        raise ProjectFormatError("project CFD-result metadata is invalid")
    view = record.get("view")
    if not isinstance(view, dict):
        raise ProjectFormatError("project CFD-result view metadata is invalid")
    try:
        source = record.get("source", "job")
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
                velocity_component=str(view.get("velocity_component", "magnitude")),
                fixed_color_range=bool(view.get("fixed_color_range", False)),
                color_range_minimum=float(view.get("color_range_minimum", 0.0)),
                color_range_maximum=float(view.get("color_range_maximum", 1.0)),
                time_step_index=(
                    int(view["time_step_index"])
                    if view.get("time_step_index") is not None
                    else None
                ),
                slice_visible=bool(view.get("slice_visible", False)),
                slice_axis=str(view.get("slice_axis", "x")),
                slice_position=float(view.get("slice_position", 0.5)),
                slice_smoothing=bool(view.get("slice_smoothing", True)),
                slice_widget_visible=bool(view.get("slice_widget_visible", True)),
                slice_context_visible=bool(view.get("slice_context_visible", True)),
            ),
            flow_path=flow_path,
            geometry_revision_id=(
                str(record["geometry_revision_id"])
                if record.get("geometry_revision_id") is not None
                else None
            ),
        )
    except (TypeError, ValueError) as error:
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
                if manifest.get("version") == _FORMAT_VERSION:
                    geometry_history, active_revision_id = _read_geometry_history(
                        manifest,
                        archive,
                        extraction_directory,
                        length_unit,
                    )
                    poly_data = None
                    source_record = None
                    source_poly_data = None
                else:
                    geometry_history = ()
                    active_revision_id = None
                    poly_data = _read_archived_poly_data(
                        archive,
                        _SURFACE_NAME,
                        extraction_directory,
                        "project surface",
                    )
                    source_record = manifest.get("source_surface")
                    source_poly_data = (
                        _read_archived_poly_data(
                            archive,
                            _SOURCE_SURFACE_NAME,
                            extraction_directory,
                            "project source surface",
                        )
                        if source_record is not None
                        else None
                    )
    except (OSError, zipfile.BadZipFile) as error:
        raise ProjectFormatError("could not read the project archive") from error

    source_value = manifest.get("source_path")
    if source_value is not None and not isinstance(source_value, str):
        raise ProjectFormatError("project source path is invalid")
    if geometry_history:
        assert active_revision_id is not None
        active_revision = next(
            revision
            for revision in geometry_history
            if revision.revision_id == active_revision_id
        )
        surface = active_revision.surface
        opening_sources = active_revision.opening_sources
        source_revision = next(
            (
                revision
                for revision in geometry_history
                if revision.operation == "source"
            ),
            None,
        )
        source_surface = (
            source_revision.surface if source_revision is not None else None
        )
        surface_is_source = (
            source_revision is not None
            and source_revision.revision_id == active_revision_id
        )
    else:
        assert poly_data is not None
        try:
            surface = SurfaceModel(
                poly_data=poly_data,
                boundaries=_read_boundaries(manifest.get("boundaries")),
                length_unit=length_unit,
            )
        except ValueError as error:
            raise ProjectFormatError("project surface data is invalid") from error
        opening_sources = _read_opening_sources(manifest)
        source_surface = None
        surface_is_source = False
        if source_record is not None:
            if not isinstance(source_record, dict) or source_poly_data is None:
                raise ProjectFormatError("project source-surface metadata is invalid")
            is_current = source_record.get("is_current")
            if not isinstance(is_current, bool):
                raise ProjectFormatError("project source-surface state is invalid")
            try:
                source_surface = SurfaceModel(
                    poly_data=source_poly_data,
                    boundaries=_read_boundaries(
                        source_record.get("boundaries"),
                        "project source surface",
                    ),
                    length_unit=length_unit,
                )
            except ValueError as error:
                raise ProjectFormatError(
                    "project source-surface data is invalid"
                ) from error
            surface_is_source = is_current

        if source_surface is None:
            current_revision = GeometryRevision(
                revision_id="geometry-0000",
                label="Current",
                operation="legacy_current",
                surface=surface,
                opening_sources=opening_sources,
            )
            geometry_history = (current_revision,)
            active_revision_id = current_revision.revision_id
        else:
            geometry_history, active_revision_id = _normalized_geometry_history(
                surface,
                opening_sources,
                source_surface,
                surface_is_source,
                None,
                None,
            )
            source_surface = geometry_history[0].surface
            surface_is_source = active_revision_id == geometry_history[0].revision_id
    volume_mesh = _read_volume_mesh(manifest, project_path)
    cfd_result = _read_cfd_result(manifest, project_path)
    revision_ids = {revision.revision_id for revision in geometry_history}
    if (
        volume_mesh is not None
        and volume_mesh.geometry_revision_id is not None
        and volume_mesh.geometry_revision_id not in revision_ids
    ):
        raise ProjectFormatError("mesh geometry revision is missing")
    if (
        cfd_result is not None
        and cfd_result.geometry_revision_id is not None
        and cfd_result.geometry_revision_id not in revision_ids
    ):
        raise ProjectFormatError("CFD geometry revision is missing")
    return ProjectData(
        surface=surface,
        source_path=Path(source_value) if source_value is not None else None,
        opening_sources=opening_sources,
        cfd_setup=_read_cfd_setup(manifest).for_boundary_ids(surface.boundaries),
        geometry_history=geometry_history,
        active_geometry_revision_id=active_revision_id,
        source_surface=source_surface,
        surface_is_source=surface_is_source,
        volume_mesh=volume_mesh,
        cfd_result=cfd_result,
    )
