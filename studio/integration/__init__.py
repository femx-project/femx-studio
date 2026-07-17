"""External solver integration without importing solver runtimes."""

from .cfd_case import (
    CfdCaseOptions,
    CfdJobFiles,
    build_forward_case,
    write_cfd_job,
)
from .cfd_job import CfdCommand, CfdJob, CfdJobState
from .cfd_result import CfdResultFiles, load_cfd_result, read_final_flow

__all__ = [
    "CfdCaseOptions",
    "CfdCommand",
    "CfdJob",
    "CfdJobFiles",
    "CfdJobState",
    "CfdResultFiles",
    "build_forward_case",
    "load_cfd_result",
    "read_final_flow",
    "write_cfd_job",
]
