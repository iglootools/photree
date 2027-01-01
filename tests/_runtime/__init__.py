"""
The runtimes of the tests: the system they run on, and what it gives them.

A test says what it needs beyond Python and a directory, and a runtime what it
provides. See docs/test-runtimes.md.
"""

from enum import StrEnum

import pytest

from tests._runtime.detection import RuntimeKind, detect_runtime, why_not_here


class Capability(StrEnum):
    """What a test can need of the runtime. The value completes "it needs ..."."""

    EXIFTOOL = "exiftool"
    SIPS = "macOS's sips"
    RENAMING_CURRENT_DIR = "a filesystem that can rename the current directory"


def add_runtime_option(parser: pytest.Parser) -> None:
    """Add `--test-runtime`."""
    # Plain strings: pytest-xdist sends the options to its workers, but no enum.
    parser.addoption(
        "--test-runtime",
        choices=[kind.value for kind in RuntimeKind],
        default=None,
        help="what the tests run on, instead of the system found"
        " (docs/test-runtimes.md)",
    )


def selected_runtime(config: pytest.Config) -> RuntimeKind:
    """Return the runtime `--test-runtime` selects, or else the one of this system."""
    selected = config.getoption("--test-runtime")
    here = detect_runtime()
    if selected is None:
        return here
    runtime = RuntimeKind(selected)
    reason = why_not_here(runtime, here=here, base_dir=config.getoption("--basetemp"))
    if reason is not None:
        raise pytest.UsageError(reason)
    return runtime
