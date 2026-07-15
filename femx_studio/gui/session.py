"""Qt adapter between the application model and GUI widgets."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from femx_studio.model import Boundary, BoundaryType, SurfaceModel
from femx_studio.processing import (
    CapResult,
    OpeningLoop,
    SurfaceSummary,
    SurfaceValidationReport,
    cap_openings,
    detect_openings,
    load_ply as _load_ply,
    load_stl as _load_stl,
    summarize_surface,
    validate_surface,
)


class StudioSession(QObject):
    """Own the surface currently displayed by the application.

    A load is committed to the session only after import, summary calculation,
    and validation have all succeeded. Widgets therefore never observe a
    partially updated state.
    """

    source_changed = Signal(str)
    surface_changed = Signal(object)
    summary_changed = Signal(object)
    validation_changed = Signal(object)
    openings_changed = Signal(object)
    boundaries_changed = Signal(object)
    status_message = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.source_path: Path | None = None
        self.surface: SurfaceModel | None = None
        self.summary: SurfaceSummary | None = None
        self.validation: SurfaceValidationReport | None = None
        self.openings: tuple[OpeningLoop, ...] = ()

    def load_surface(self, path: str | Path, length_unit: str = "mm") -> SurfaceModel:
        """Import an STL or PLY, validate it, and publish the session state."""

        source_path = Path(path).expanduser().resolve()
        loaders = {
            ".stl": _load_stl,
            ".ply": _load_ply,
        }
        try:
            loader = loaders[source_path.suffix.lower()]
        except KeyError as error:
            raise ValueError(
                f"unsupported surface format '{source_path.suffix or '(none)'}'; "
                "expected .stl or .ply"
            ) from error

        surface = loader(source_path, length_unit=length_unit)
        summary = summarize_surface(surface)
        validation = validate_surface(surface)

        self.source_path = source_path
        self.surface = surface
        self.summary = summary
        self.validation = validation
        self.openings = ()

        self.source_changed.emit(str(source_path))
        self.surface_changed.emit(surface)
        self.summary_changed.emit(summary)
        self.validation_changed.emit(validation)
        self.openings_changed.emit(self.openings)
        self.status_message.emit(
            f"Loaded {source_path.name}: {summary.num_triangles:,} triangles"
        )
        return surface

    def load_stl(self, path: str | Path, length_unit: str = "mm") -> SurfaceModel:
        """Backward-compatible alias for :meth:`load_surface`."""

        return self.load_surface(path, length_unit)

    def load_ply(self, path: str | Path, length_unit: str = "mm") -> SurfaceModel:
        """Load a PLY through the generic surface-import path."""

        return self.load_surface(path, length_unit)

    def detect_openings(self) -> tuple[OpeningLoop, ...]:
        """Find every closed boundary loop on the current surface."""

        if self.surface is None:
            raise RuntimeError("load a surface before detecting openings")
        openings = detect_openings(self.surface)
        self.openings = openings
        self.openings_changed.emit(openings)
        self.status_message.emit(f"Detected {len(openings)} opening(s)")
        return openings

    def cap_detected_openings(self) -> CapResult:
        """Cap all currently detected opening loops and publish the result."""

        if self.surface is None:
            raise RuntimeError("load a surface before capping openings")
        if not self.openings:
            raise RuntimeError("detect one or more openings before creating caps")

        result = cap_openings(self.surface, self.openings)
        summary = summarize_surface(result.surface)

        self.surface = result.surface
        self.summary = summary
        self.validation = result.validation
        self.openings = ()

        self.surface_changed.emit(result.surface)
        self.summary_changed.emit(summary)
        self.validation_changed.emit(result.validation)
        self.openings_changed.emit(self.openings)
        self.status_message.emit(
            f"Created {len(result.created_boundary_ids)} cap boundary(ies)"
        )
        return result

    def update_boundary(
        self,
        boundary_id: int,
        name: str,
        kind: BoundaryType | str,
    ) -> Boundary:
        """Replace editable metadata while preserving the stable boundary ID."""

        if self.surface is None:
            raise RuntimeError("load a surface before editing boundaries")
        try:
            current = self.surface.boundaries[boundary_id]
        except KeyError as error:
            raise ValueError(f"unknown boundary ID: {boundary_id}") from error

        updated = Boundary(
            boundary_id=current.boundary_id,
            name=name,
            kind=BoundaryType(kind),
            source=current.source,
            color=current.color,
        )
        boundaries = dict(self.surface.boundaries)
        boundaries[boundary_id] = updated
        surface = SurfaceModel(
            poly_data=self.surface.poly_data,
            boundaries=boundaries,
            length_unit=self.surface.length_unit,
        )

        self.surface = surface
        self.boundaries_changed.emit(surface)
        self.status_message.emit(
            f"Updated boundary {boundary_id}: {updated.name} ({updated.kind.value})"
        )
        return updated
