"""Shared test fixtures."""

import contextlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NoReturn

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:  # noqa: DC02 -- pytest calls it
    """Add ``--weekly``, which the weekly workflows pass."""
    parser.addoption(
        "--weekly",
        action="store_true",
        help="run the tests marked weekly too",
    )


def pytest_collection_modifyitems(  # noqa: DC02 -- pytest calls it
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    """Leave out the tests marked weekly, unless they were asked for."""
    if config.getoption("--weekly"):
        return
    left_out = [i for i in items if i.get_closest_marker("weekly") is not None]
    if left_out:
        config.hook.pytest_deselected(items=left_out)
        items[:] = [i for i in items if i not in left_out]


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
