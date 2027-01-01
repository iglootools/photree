"""Finds the runtime the tests run on."""

import platform
import sys
from enum import StrEnum
from pathlib import Path

_WINDOWS_DRIVES = Path("/mnt")
"""Where WSL mounts the Windows drives."""


class RuntimeKind(StrEnum):
    """What the tests run on, as `--test-runtime` names it."""

    LINUX = "linux"
    MACOS = "macos"
    WSL2 = "wsl2"
    WSL2_WINDOWS_DRIVE = "wsl2-windows-drive"


class UnknownRuntimeError(RuntimeError):
    """The tests run on a system photree does not support."""

    def __init__(self, system: str) -> None:
        super().__init__(f"no test runtime is for {system}: see docs/test-runtimes.md")


def detect_runtime(
    system: str = sys.platform,
    kernel: str = platform.release(),
) -> RuntimeKind:
    """Return the runtime of *system*, with the kernel of release *kernel*."""
    match system:
        case "darwin":
            return RuntimeKind.MACOS
        # The release of WSL2's kernel ends with "-microsoft-standard-WSL2".
        case "linux" if "microsoft" in kernel.lower():
            return RuntimeKind.WSL2
        case "linux":
            return RuntimeKind.LINUX
        case _:
            raise UnknownRuntimeError(system)


def why_not_here(
    runtime: RuntimeKind,
    *,
    here: RuntimeKind,
    base_dir: Path | str | None,
) -> str | None:
    """
    Return why the tests cannot run on *runtime*, or None if they can.

    *here* is the runtime of this system, and *base_dir* where the tests write, when
    pytest was told.
    """
    if runtime is RuntimeKind.WSL2_WINDOWS_DRIVE and here is RuntimeKind.WSL2:
        on_drive = base_dir is not None and Path(base_dir).is_relative_to(
            _WINDOWS_DRIVES,
        )
        return None if on_drive else f"{runtime} needs --basetemp=/mnt/c/<directory>"
    return None if runtime is here else f"{runtime} cannot run here: this is {here}"
