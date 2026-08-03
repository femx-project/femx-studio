"""Persistent geometry revisions produced by preprocessing operations."""

from __future__ import annotations

from dataclasses import dataclass

from .boundary import BoundarySource
from .surface import SurfaceModel


@dataclass(frozen=True, slots=True)
class GeometryRevision:
    """One immutable point in the linear surface-processing history."""

    revision_id: str
    label: str
    operation: str
    surface: SurfaceModel
    opening_sources: tuple[BoundarySource, ...] = ()

    def __post_init__(self) -> None:
        if not self.revision_id or not self.revision_id.strip():
            raise ValueError("geometry revision ID must not be empty")
        if not self.label or not self.label.strip():
            raise ValueError("geometry revision label must not be empty")
        if not self.operation or not self.operation.strip():
            raise ValueError("geometry revision operation must not be empty")
        self.surface.validate()
        if any(
            not isinstance(source, BoundarySource) for source in self.opening_sources
        ):
            raise ValueError("geometry opening sources must be BoundarySource values")
