"""
Which tests run where.

A test declares what it needs, with ``@pytest.mark.needs(Capability.EXIFTOOL)``, and
``PROVIDES`` what each runtime provides. A test runs where all it needs is provided.
See docs/test-runtimes.md, whose matrix is generated from both.
"""

from collections.abc import Mapping

import pytest

from tests._runtime import Capability
from tests._runtime.detection import RuntimeKind

PROVIDES: Mapping[RuntimeKind, frozenset[Capability]] = {
    RuntimeKind.LINUX: frozenset(
        {Capability.EXIFTOOL, Capability.RENAMING_CURRENT_DIR},
    ),
    RuntimeKind.MACOS: frozenset(
        {Capability.EXIFTOOL, Capability.SIPS, Capability.RENAMING_CURRENT_DIR},
    ),
    RuntimeKind.WSL2: frozenset(
        {Capability.EXIFTOOL, Capability.RENAMING_CURRENT_DIR},
    ),
    # Once the current directory is renamed, WSL no longer finds the files in it, as
    # docs/installation.md tells users.
    RuntimeKind.WSL2_WINDOWS_DRIVE: frozenset({Capability.EXIFTOOL}),
}
"""
What a test can count on, in the order of the matrix.

A promise: a test that needs it then runs, and fails when it is not there after all,
so that a runtime cannot lose something and its tests skip without a word.
"""


EXIFTOOL_TESTS = "tests/integration_fs/"
"""
The tests that all need exiftool, without saying so.

Most run commands that read dates with it, often as a side effect of an import or a
refresh, which a mark on each would be forgotten for.
"""


def needs_of(item: pytest.Item) -> frozenset[Capability]:
    """Return what a test needs: its marks, and exiftool where all tests do."""
    marked = {need for mark in item.iter_markers("needs") for need in mark.args}
    runs_commands = item.nodeid.startswith(EXIFTOOL_TESTS)
    return frozenset(marked | ({Capability.EXIFTOOL} if runs_commands else set()))


def missing(needs: frozenset[Capability], runtime: RuntimeKind) -> list[Capability]:
    """Return what *runtime* lacks of *needs*, in the order they are declared."""
    return [need for need in Capability if need in needs - PROVIDES[runtime]]


def runs_nowhere(
    needs: frozenset[Capability],
    provides: Mapping[RuntimeKind, frozenset[Capability]] = PROVIDES,
) -> bool:
    """Tell whether no runtime provides all of *needs*."""
    return not any(needs <= provided for provided in provides.values())


def why_skipped(needs: frozenset[Capability], runtime: RuntimeKind) -> str | None:
    """Return why a test with these *needs* does not run here, or None if it does."""
    if lacking := missing(needs, runtime):
        return f"{runtime} does not provide: {'; '.join(lacking)}"
    return None


def skip_what_cannot_run(items: list[pytest.Item], runtime: RuntimeKind) -> None:
    """Skip the tests that cannot run here. Raises when one would run nowhere."""
    for item in items:
        needs = needs_of(item)
        if runs_nowhere(needs):
            wanted = "; ".join(sorted(needs))
            message = f"{item.nodeid} runs on no test runtime. It needs: {wanted}"
            raise pytest.UsageError(message)
        reason = why_skipped(needs, runtime)
        if reason is not None:
            item.add_marker(pytest.mark.skip(reason=reason))
