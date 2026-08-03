"""External solver integration without importing solver runtimes."""

from .cfd_case import (
    CfdCaseOptions,
    CfdJobFiles,
    build_forward_case,
    is_cfd_job_directory,
    next_cfd_job_directory,
    write_cfd_job,
)
from .cfd_job import CfdCommand, CfdJob, CfdJobState
from .cfd_result import (
    CfdFlowSeries,
    CfdResultFiles,
    load_cfd_result,
    read_final_flow,
)
from .cfd_runtime import (
    CFD_RUNTIME_ENVIRONMENT_VARIABLE,
    CFD_RUNTIME_SETTING_KEY,
    CfdRuntime,
    CfdRuntimeError,
    CfdRuntimeLocator,
)

__all__ = [
    "CfdCaseOptions",
    "CfdCommand",
    "CfdFlowSeries",
    "CfdJob",
    "CfdJobFiles",
    "CfdJobState",
    "CfdResultFiles",
    "CfdRuntime",
    "CfdRuntimeError",
    "CfdRuntimeLocator",
    "CFD_RUNTIME_ENVIRONMENT_VARIABLE",
    "CFD_RUNTIME_SETTING_KEY",
    "build_forward_case",
    "is_cfd_job_directory",
    "load_cfd_result",
    "next_cfd_job_directory",
    "read_final_flow",
    "write_cfd_job",
]
