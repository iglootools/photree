"""Says at the end of a run which tests the runtime could not run, and which one can."""

from collections import Counter
from collections.abc import Iterable, Mapping

from tests._runtime import Capability
from tests._runtime.capabilities import PROVIDES
from tests._runtime.detection import RuntimeKind

LACKING = "photree-lacking"
"""
The property of a test's report that names a capability the runtime lacks.

Properties reach the process that prints the summary, which with pytest-xdist runs no
test itself.
"""


def count_lacking(properties: Iterable[tuple[str, object]]) -> Counter[Capability]:
    """Count the capabilities that the properties of all reports name."""
    return Counter(Capability(str(v)) for name, v in properties if name == LACKING)


def format_not_run(
    lacking: Mapping[Capability, int],
    runtime: RuntimeKind,
    provides: Mapping[RuntimeKind, frozenset[Capability]] = PROVIDES,
) -> list[str]:
    """Return what to print: nothing when *runtime* could run every test."""
    if not lacking:
        return []
    able = [kind for kind, provided in provides.items() if lacking.keys() <= provided]
    return [
        f"{runtime} did not run every test:",
        *(
            f"  {count} {'test needs' if count == 1 else 'tests need'} {capability}"
            for capability, count in lacking.items()
        ),
        *([f"They run on: {', '.join(able)}"] if able else []),
    ]
