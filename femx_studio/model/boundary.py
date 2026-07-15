"""Boundary metadata for labeled vascular surfaces."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class BoundaryType(str, Enum):
    """Semantic boundary kinds used by femx-studio."""

    WALL = "wall"
    INLET = "inlet"
    OUTLET = "outlet"
    OTHER = "other"


class BoundarySource(str, Enum):
    """How a boundary was introduced into the surface model."""

    WALL = "wall"
    ORIGINAL_OPENING = "original_opening"
    CUT = "cut"
    SYNTHETIC = "synthetic"


@dataclass(frozen=True, slots=True)
class Boundary:
    """Stable metadata associated with one surface ``boundary_id``."""

    boundary_id: int
    name: str
    kind: BoundaryType
    source: BoundarySource
    color: tuple[float, float, float] = (0.7, 0.7, 0.7)

    def __post_init__(self) -> None:
        if isinstance(self.boundary_id, bool) or self.boundary_id < 0:
            raise ValueError("boundary_id must be a nonnegative integer")

        name = self.name.strip()
        if not name:
            raise ValueError("boundary name must not be empty")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "kind", BoundaryType(self.kind))
        object.__setattr__(self, "source", BoundarySource(self.source))

        if len(self.color) != 3 or any(not 0.0 <= value <= 1.0 for value in self.color):
            raise ValueError("boundary color must contain three values in [0, 1]")
        object.__setattr__(self, "color", tuple(float(value) for value in self.color))
