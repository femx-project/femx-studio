import json
from pathlib import Path

import pytest

from studio.integration import CfdFlowSeries, load_cfd_result


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


def test_loads_completed_result_manifest(tmp_path: Path) -> None:
    for name in ("flow.xdmf", "flow.h5", "case.yaml"):
        (tmp_path / name).write_text("data", encoding="utf-8")
    _write_json(
        tmp_path / "status.json",
        {
            "format": "femx-cfd-forward-status",
            "version": 1,
            "state": "complete",
        },
    )
    _write_json(
        tmp_path / "result.json",
        {
            "format": "femx-cfd-forward-result",
            "version": 1,
            "flow": "flow.xdmf",
            "data": "flow.h5",
            "case": "case.yaml",
        },
    )

    result = load_cfd_result(tmp_path)

    assert result.flow_path == tmp_path / "flow.xdmf"
    assert result.data_path == tmp_path / "flow.h5"


def test_rejects_incomplete_result(tmp_path: Path) -> None:
    _write_json(
        tmp_path / "status.json",
        {
            "format": "femx-cfd-forward-status",
            "version": 1,
            "state": "running",
        },
    )

    with pytest.raises(ValueError, match="completed"):
        load_cfd_result(tmp_path)


def test_rejects_manifest_path_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.xdmf"
    outside.write_text("data", encoding="utf-8")
    for name in ("flow.h5", "case.yaml"):
        (tmp_path / name).write_text("data", encoding="utf-8")
    _write_json(
        tmp_path / "status.json",
        {
            "format": "femx-cfd-forward-status",
            "version": 1,
            "state": "complete",
        },
    )
    _write_json(
        tmp_path / "result.json",
        {
            "format": "femx-cfd-forward-result",
            "version": 1,
            "flow": "../outside.xdmf",
            "data": "flow.h5",
            "case": "case.yaml",
        },
    )

    with pytest.raises(ValueError, match="escapes"):
        load_cfd_result(tmp_path)


def test_reads_each_saved_xdmf_time_step(tmp_path: Path) -> None:
    grids = []
    for index, (time, speed) in enumerate(((0.0, 1.0), (0.25, 2.0))):
        velocity = " ".join(f"{speed} 0 0" for _ in range(4))
        grids.append(
            f"""
            <Grid Name="Step{index}" GridType="Uniform">
              <Time Value="{time}"/>
              <Topology TopologyType="Tetrahedron" NumberOfElements="1">
                <DataItem Dimensions="1 4" NumberType="Int" Format="XML">
                  0 1 2 3
                </DataItem>
              </Topology>
              <Geometry GeometryType="XYZ">
                <DataItem Dimensions="4 3" NumberType="Float" Format="XML">
                  0 0 0  1 0 0  0 1 0  0 0 1
                </DataItem>
              </Geometry>
              <Attribute Name="velocity" AttributeType="Vector" Center="Node">
                <DataItem Dimensions="4 3" NumberType="Float" Format="XML">
                  {velocity}
                </DataItem>
              </Attribute>
            </Grid>
            """
        )
    path = tmp_path / "flow.xdmf"
    path.write_text(
        """
        <?xml version="1.0"?>
        <Xdmf Version="2.0">
          <Domain>
            <Grid Name="time_series" GridType="Collection" CollectionType="Temporal">
        """.lstrip()
        + "".join(grids)
        + """
            </Grid>
          </Domain>
        </Xdmf>
        """,
        encoding="utf-8",
    )

    series = CfdFlowSeries(path)
    initial = series.read_step(0)
    final = series.read_step(1)

    assert series.times == (0.0, 0.25)
    assert initial.GetPointData().GetArray("velocity").GetTuple3(0) == (1.0, 0.0, 0.0)
    assert final.GetPointData().GetArray("velocity").GetTuple3(0) == (2.0, 0.0, 0.0)

    with pytest.raises(IndexError, match="out of range"):
        series.read_step(2)


def test_rejects_xdmf_without_nodal_velocity(tmp_path: Path) -> None:
    path = tmp_path / "flow.xdmf"
    path.write_text(
        """<?xml version="1.0"?>
        <Xdmf Version="2.0">
          <Domain>
            <Grid Name="flow" GridType="Uniform">
              <Topology TopologyType="Tetrahedron" NumberOfElements="1">
                <DataItem Dimensions="1 4" NumberType="Int" Format="XML">
                  0 1 2 3
                </DataItem>
              </Topology>
              <Geometry GeometryType="XYZ">
                <DataItem Dimensions="4 3" NumberType="Float" Format="XML">
                  0 0 0  1 0 0  0 1 0  0 0 1
                </DataItem>
              </Geometry>
            </Grid>
          </Domain>
        </Xdmf>
        """,
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="nodal velocity"):
        CfdFlowSeries(path).read_step(0)


def test_reports_missing_hdf5_referenced_by_xdmf(tmp_path: Path) -> None:
    path = tmp_path / "flow.xdmf"
    path.write_text(
        """<?xml version="1.0"?>
        <Xdmf Version="2.0">
          <Domain>
            <Grid Name="flow" GridType="Uniform">
              <Topology TopologyType="Tetrahedron" NumberOfElements="1">
                <DataItem Dimensions="1 4" NumberType="Int" Format="HDF">
                  missing-flow.h5:/Mesh/topology
                </DataItem>
              </Topology>
            </Grid>
          </Domain>
        </Xdmf>
        """,
        encoding="utf-8",
    )

    with pytest.raises(FileNotFoundError, match=r"missing HDF5.*missing-flow\.h5"):
        CfdFlowSeries(path)


def test_rejects_non_xdmf_flow_file(tmp_path: Path) -> None:
    path = tmp_path / "flow.vtu"
    path.write_text("data", encoding="utf-8")

    with pytest.raises(ValueError, match="must be an XDMF"):
        CfdFlowSeries(path)
