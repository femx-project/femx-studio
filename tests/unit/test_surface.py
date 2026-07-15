"""Surface data-contract tests."""

import numpy as np

from tests.helpers import capped_cylinder_surface


def test_capped_cylinder_has_expected_surface_contract() -> None:
    surface = capped_cylinder_surface(resolution=12)

    assert surface.num_points == 26
    assert surface.num_triangles == 48
    assert surface.points().shape == (26, 3)
    assert surface.triangles().shape == (48, 3)
    assert set(np.unique(surface.boundary_ids())) == {0, 1, 2}
    assert [surface.boundaries[index].name for index in range(3)] == [
        "wall",
        "inlet",
        "outlet",
    ]
