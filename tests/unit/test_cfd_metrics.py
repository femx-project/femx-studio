"""Pre-run Reynolds and CFL estimates."""

import math

import pytest

from studio.model import (
    CfdBoundaryCondition,
    CfdBoundaryConditionKind,
    CfdMetricsError,
    CfdSetup,
    SurfaceModel,
    estimate_cfd_flow_metrics,
)
from tests.helpers import capped_cylinder_surface


def _surface() -> SurfaceModel:
    original = capped_cylinder_surface(resolution=24, radius=1.0, length=4.0)
    return SurfaceModel(
        original.poly_data,
        original.boundaries,
        length_unit="mm",
    )


def _setup(profile: str = "poisson") -> CfdSetup:
    return CfdSetup(
        density=1050.0,
        dynamic_viscosity=0.0035,
        time_step=0.001,
        boundary_conditions=(
            CfdBoundaryCondition(0, CfdBoundaryConditionKind.VELOCITY_INLET),
            CfdBoundaryCondition(
                1,
                CfdBoundaryConditionKind.VELOCITY_INLET,
                value=0.2,
                profile=profile,
            ),
            CfdBoundaryCondition(2, CfdBoundaryConditionKind.PRESSURE),
        ),
    )


def test_estimates_poisson_reynolds_and_maximum_cfl_in_si_units() -> None:
    metrics = estimate_cfd_flow_metrics(
        _surface(),
        _setup(),
        minimum_edge_length=0.4,
    )

    expected_diameter = 2.0 * math.cos(math.pi / 24.0) * 1.0e-3
    assert metrics.hydraulic_diameter == pytest.approx(expected_diameter)
    assert metrics.minimum_edge_length == pytest.approx(0.4e-3)
    assert metrics.peak_velocity == pytest.approx(0.2)
    assert metrics.estimated_mean_velocity == pytest.approx(0.1)
    assert metrics.reynolds_number == pytest.approx(
        1050.0 * 0.1 * expected_diameter / 0.0035
    )
    assert metrics.estimated_max_cfl == pytest.approx(0.5)
    assert metrics.recommended_time_step == pytest.approx(0.002)


def test_uniform_profile_uses_configured_velocity_as_the_mean() -> None:
    metrics = estimate_cfd_flow_metrics(
        _surface(),
        _setup("uniform"),
        minimum_edge_length=0.4,
    )

    assert metrics.estimated_mean_velocity == pytest.approx(0.2)


def test_requires_a_mesh_edge_size_metric() -> None:
    with pytest.raises(CfdMetricsError, match="edge-size metric"):
        estimate_cfd_flow_metrics(_surface(), _setup(), None)
