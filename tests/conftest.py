"""Shared test fixtures."""

import contextlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NoReturn

import pytest

from tests._runtime import add_runtime_option, selected_runtime
from tests._runtime.capabilities import missing, needs_of, skip_what_cannot_run
from tests._runtime.not_run import LACKING, count_lacking, format_not_run


def pytest_addoption(parser: pytest.Parser) -> None:  # noqa: DC02 -- pytest calls it
    """Add ``--test-runtime``, and ``--weekly``, which the weekly workflows pass."""
    add_runtime_option(parser)
    parser.addoption(
        "--weekly",
        action="store_true",
        help="run the tests marked weekly too",
    )


def pytest_collection_modifyitems(  # noqa: DC02 -- pytest calls it
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    """
    Run each test where what it needs is provided.

    Those marked weekly are left out, unless they were asked for.
    """
    runtime = selected_runtime(config)
    skip_what_cannot_run(items, runtime)
    for item in items:
        lacking = missing(needs_of(item), runtime)
        item.user_properties.extend((LACKING, need.value) for need in lacking)
    if config.getoption("--weekly"):
        return
    left_out = [i for i in items if i.get_closest_marker("weekly") is not None]
    if left_out:
        config.hook.pytest_deselected(items=left_out)
        items[:] = [i for i in items if i not in left_out]


def pytest_terminal_summary(  # noqa: DC02 -- pytest calls it
    terminalreporter: pytest.TerminalReporter,
    config: pytest.Config,
) -> None:
    """Say which tests the runtime could not run."""
    lacking = count_lacking(
        p
        for report in terminalreporter.getreports("skipped")
        for p in report.user_properties
    )
    for line in format_not_run(lacking, selected_runtime(config)):
        terminalreporter.write_line(line, yellow=True)


@pytest.fixture
def monkeypatch() -> NoReturn:
    """
    Replace pytest's fixture for every test: tests do not patch.

    Inject a fake through a parameter instead (docs/guidelines/testing.md, Patches).
    The documented exceptions use ``pytest.MonkeyPatch``, which ruff bans
    everywhere else (TID251), through a fixture of their own in the test
    module.
    """
    pytest.fail(
        "The monkeypatch fixture is disabled: inject a fake through a parameter"
        " instead (docs/guidelines/testing.md, Patches).",
        pytrace=False,
    )


@pytest.fixture
def chdir() -> Iterator[Callable[[Path], None]]:
    """
    Change the working directory until the end of the test.

    Stands in for ``monkeypatch.chdir``, which went with the fixture above.
    """
    with contextlib.ExitStack() as stack:
        yield lambda path: stack.enter_context(contextlib.chdir(path))
