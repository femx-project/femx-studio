"""Portable project archives for restoring an edited studio session."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from vtk import vtkPolyData, vtkXMLPolyDataReader, vtkXMLPolyDataWriter

from studio.model import Boundary, BoundarySource, BoundaryType, SurfaceModel


PROJECT_EXTENSION = ".femxstudio"
_FORMAT_NAME = "femx-studio-project"
_FORMAT_VERSION = 1
_MANIFEST_NAME = "manifest.json"
_SURFACE_NAME = "surface.vtp"


class ProjectFormatError(ValueError):
    """Raised when a project archive is missing or contains invalid data."""


@dataclass(frozen=True, slots=True)
class ProjectData:
    """The persisted state needed to resume one editing session."""

    surface: SurfaceModel
    source_path: Path | None
    opening_sources: tuple[BoundarySource, ...]


def _manifest_for(surface: SurfaceModel,
                  source_path: Path | None,
                  opening_sources: tuple[BoundarySource, ...]
    ) -> dict[str, object]:
    return {
        "format": _FORMAT_NAME,
        "version": _FORMAT_VERSION,
        "source_path": str(source_path) if source_path is not None else None,
        "length_unit": surface.length_unit,
        "boundaries": [
            {
                "boundary_id": boundary.boundary_id,
                "name": boundary.name,
                "kind": boundary.kind.value,
                "source": boundary.source.value,
                "color": list(boundary.color),
            }
            for _, boundary in sorted(surface.boundaries.items())
        ],
        "opening_sources": [source.value for source in opening_sources],
    }


def save_project(path: str | Path,
                 surface: SurfaceModel,
                 source_path: Path | None,
                 opening_sources: tuple[BoundarySource, ...]
    ) -> Path:
    """Atomically save the current edited surface and metadata as one archive."""

    destination = Path(path).expanduser().resolve()
    if not destination.parent.is_dir():
        raise FileNotFoundError(f"project directory does not exist: {destination.parent}")
    surface.validate()
    manifest = _manifest_for(surface, source_path, opening_sources)

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=".tmp",
        dir=destination.parent,
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        with tempfile.TemporaryDirectory(prefix="femx-studio-project-") as directory:
            surface_path = Path(directory) / _SURFACE_NAME
            writer = vtkXMLPolyDataWriter()
            writer.SetFileName(str(surface_path))
            writer.SetInputData(surface.poly_data)
            writer.SetDataModeToBinary()
            if writer.Write() != 1:
                raise OSError("VTK could not serialize the project surface")

            with zipfile.ZipFile(
                temporary_path,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
            ) as archive:
                archive.writestr(
                    _MANIFEST_NAME,
                    json.dumps(manifest, indent=2, sort_keys=True),
                )
                archive.write(surface_path, _SURFACE_NAME)
        os.replace(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)
    return destination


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
            f"unsupported project version: {manifest.get('version')!r}"
        )
    return manifest


def _read_boundaries(manifest: dict[str, object]) -> dict[int, Boundary]:
    records = manifest.get("boundaries")
    if not isinstance(records, list) or not records:
        raise ProjectFormatError("project contains no boundary metadata")
    boundaries: dict[int, Boundary] = {}
    try:
        for record in records:
            if not isinstance(record, dict):
                raise TypeError
            boundary = Boundary(
                boundary_id=record["boundary_id"],
                name=record["name"],
                kind=BoundaryType(record["kind"]),
                source=BoundarySource(record["source"]),
                color=tuple(record["color"]),
            )
            if boundary.boundary_id in boundaries:
                raise ValueError("duplicate boundary ID")
            boundaries[boundary.boundary_id] = boundary
    except (KeyError, TypeError, ValueError) as error:
        raise ProjectFormatError("project boundary metadata is invalid") from error
    return boundaries


def _read_opening_sources(
    manifest: dict[str, object],
) -> tuple[BoundarySource, ...]:
    records = manifest.get("opening_sources")
    if not isinstance(records, list):
        raise ProjectFormatError("project opening metadata is invalid")
    try:
        return tuple(BoundarySource(record) for record in records)
    except ValueError as error:
        raise ProjectFormatError("project opening metadata is invalid") from error


def load_project(path: str | Path) -> ProjectData:
    """Load and validate a project archive without mutating the active session."""

    project_path = Path(path).expanduser().resolve()
    try:
        with zipfile.ZipFile(project_path, mode="r") as archive:
            manifest = _read_manifest(archive)
            with tempfile.TemporaryDirectory(
                prefix="femx-studio-project-"
            ) as directory:
                surface_path = Path(directory) / _SURFACE_NAME
                try:
                    with archive.open(_SURFACE_NAME) as source, surface_path.open(
                        "wb"
                    ) as destination:
                        shutil.copyfileobj(source, destination)
                except KeyError as error:
                    raise ProjectFormatError("project surface is missing") from error

                reader = vtkXMLPolyDataReader()
                reader.SetFileName(str(surface_path))
                reader.Update()
                poly_data = vtkPolyData()
                poly_data.DeepCopy(reader.GetOutput())
    except (OSError, zipfile.BadZipFile) as error:
        raise ProjectFormatError("could not read the project archive") from error

    source_value = manifest.get("source_path")
    if source_value is not None and not isinstance(source_value, str):
        raise ProjectFormatError("project source path is invalid")
    length_unit = manifest.get("length_unit")
    if not isinstance(length_unit, str):
        raise ProjectFormatError("project length unit is invalid")
    try:
        surface = SurfaceModel(
            poly_data=poly_data,
            boundaries=_read_boundaries(manifest),
            length_unit=length_unit,
        )
    except ValueError as error:
        raise ProjectFormatError("project surface data is invalid") from error
    return ProjectData(
        surface=surface,
        source_path=Path(source_value) if source_value is not None else None,
        opening_sources=_read_opening_sources(manifest),
    )
