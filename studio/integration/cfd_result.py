"""Validate and read femx-cfd forward result artifacts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from vtk import vtkXdmfReader
from vtkmodules.vtkCommonDataModel import vtkDataSet
from vtkmodules.vtkCommonExecutionModel import vtkStreamingDemandDrivenPipeline


STATUS_FORMAT = "femx-cfd-forward-status"
RESULT_FORMAT = "femx-cfd-forward-result"
RESULT_VERSION = 1


@dataclass(frozen=True, slots=True)
class CfdResultFiles:
    """Validated files produced by one completed femx-cfd forward run."""

    directory: Path
    flow_path: Path
    data_path: Path
    case_path: Path


class CfdFlowSeries:
    """Read individual saved time levels from one XDMF flow trajectory."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser().resolve()
        if self.path.suffix.casefold() not in {".xdmf", ".xmf"}:
            raise ValueError("CFD flow result must be an XDMF file")
        if not self.path.is_file():
            raise FileNotFoundError(f"CFD XDMF result does not exist: {self.path}")
        _validate_xdmf_dependencies(self.path)
        self._reader = vtkXdmfReader()
        self._reader.SetFileName(str(self.path))
        self._reader.UpdateInformation()
        information = self._reader.GetOutputInformation(0)
        time_steps = vtkStreamingDemandDrivenPipeline.TIME_STEPS()
        if information.Has(time_steps):
            count = information.Length(time_steps)
            self.times = tuple(
                float(information.Get(time_steps, index)) for index in range(count)
            )
        else:
            self.times = (0.0,)
        if not self.times:
            self.times = (0.0,)

    def read_step(self, index: int) -> vtkDataSet:
        """Read and detach one trajectory step by its zero-based index."""

        if not -len(self.times) <= index < len(self.times):
            raise IndexError(f"CFD time-step index is out of range: {index}")
        normalized_index = index % len(self.times)
        self._reader.UpdateTimeStep(self.times[normalized_index])
        self._reader.Update()
        output = self._reader.GetOutputDataObject(0)
        if not isinstance(output, vtkDataSet) or output.GetNumberOfPoints() == 0:
            raise ValueError(f"CFD flow contains no mesh points: {self.path}")
        velocity = output.GetPointData().GetArray("velocity")
        if velocity is None or velocity.GetNumberOfComponents() < 3:
            raise ValueError("CFD flow is missing the nodal velocity field")
        detached = output.NewInstance()
        detached.DeepCopy(output)
        return detached


def _validate_xdmf_dependencies(path: Path) -> None:
    """Report malformed XDMF and missing external HDF5 files clearly."""

    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError) as error:
        raise ValueError(f"invalid CFD XDMF file: {path}") from error

    for element in root.iter():
        attributes = {key.casefold(): value for key, value in element.attrib.items()}
        if attributes.get("format", "").casefold() != "hdf":
            continue
        reference = (element.text or "").strip()
        file_name, separator, _dataset = reference.rpartition(":/")
        if not separator or not file_name:
            raise ValueError(f"invalid HDF5 reference in CFD XDMF: {reference!r}")
        data_path = Path(file_name).expanduser()
        if not data_path.is_absolute():
            data_path = path.parent / data_path
        data_path = data_path.resolve()
        if not data_path.is_file():
            raise FileNotFoundError(
                f"CFD XDMF references a missing HDF5 file: {data_path}"
            )


def _json_object(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid CFD result metadata: {path}") from error
    if not isinstance(value, dict):
        raise ValueError(f"CFD result metadata must be an object: {path}")
    return value


def _result_file(directory: Path, value: object, name: str) -> Path:
    if not isinstance(value, str) or not value:
        raise ValueError(f"CFD result is missing '{name}'")
    relative = Path(value)
    if relative.is_absolute():
        raise ValueError(f"CFD result '{name}' must be a relative path")
    path = (directory / relative).resolve()
    if directory not in path.parents:
        raise ValueError(f"CFD result '{name}' escapes its result directory")
    if not path.is_file():
        raise ValueError(f"CFD result file does not exist: {path}")
    return path


def load_cfd_result(directory: str | Path) -> CfdResultFiles:
    """Validate completion status and resolve the declared result files."""

    result_directory = Path(directory).expanduser().resolve()
    status = _json_object(result_directory / "status.json")
    if (
        status.get("format") != STATUS_FORMAT
        or status.get("version") != RESULT_VERSION
        or status.get("state") != "complete"
    ):
        raise ValueError("CFD status does not describe a completed result")

    manifest = _json_object(result_directory / "result.json")
    if (
        manifest.get("format") != RESULT_FORMAT
        or manifest.get("version") != RESULT_VERSION
    ):
        raise ValueError("unsupported CFD result manifest")
    return CfdResultFiles(
        directory=result_directory,
        flow_path=_result_file(result_directory, manifest.get("flow"), "flow"),
        data_path=_result_file(result_directory, manifest.get("data"), "data"),
        case_path=_result_file(result_directory, manifest.get("case"), "case"),
    )


def read_final_flow(path: str | Path) -> vtkDataSet:
    """Read and detach the final time level from a femx XDMF trajectory."""

    return CfdFlowSeries(path).read_step(-1)
