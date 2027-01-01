"""Tests for the matrix of docs/test-runtimes.md."""

import pytest
from iglootools.api import Suite
from iglootools_photree.testmatrix import CollectedTest, CollectionError, format_matrix

from tests._runtime import Capability

_SUITES = [
    Suite("unit", ("tests/",), ("tests/fs/",), "auto", quick=True, needs=()),
    Suite("fs", ("tests/fs/",), (), "auto", quick=False, needs=()),
]
_NOTHING = frozenset[Capability]()
_SIPS = frozenset({Capability.SIPS})


def _rows(tests: list[CollectedTest]) -> list[str]:
    return [r for r in format_matrix(tests, _SUITES).splitlines() if r[:3] == "| `"]


def test_a_suite_has_a_row_and_its_tests_that_need_more_another() -> None:
    rows = _rows(
        [
            CollectedTest("tests/test_a.py", _NOTHING),
            CollectedTest("tests/fs/test_b.py", _NOTHING),
            CollectedTest("tests/fs/test_b.py", _NOTHING),
            CollectedTest("tests/fs/test_sips.py", _SIPS),
        ],
    )

    everywhere = "| **runs** | **runs** | **runs** | **runs** |"
    assert rows == [
        f"| `unit` | `tests` | nothing {everywhere}",
        f"| `fs` | `tests/fs` | nothing {everywhere}",
        "| `fs` | `tests/fs/test_sips.py` | macOS's sips | no | **runs** | no | no |",
    ]


def test_the_tests_of_a_suite_that_need_less_have_no_row() -> None:
    rows = _rows(
        [
            CollectedTest("tests/fs/test_sips.py", _SIPS),
            CollectedTest("tests/fs/test_sips.py", _SIPS),
            CollectedTest("tests/fs/test_b.py", _NOTHING),
        ],
    )

    assert rows == ["| `fs` | `tests/fs` | macOS's sips | no | **runs** | no | no |"]


def test_a_test_outside_every_suite_is_an_error() -> None:
    with pytest.raises(CollectionError, match="in no suite"):
        format_matrix([CollectedTest("other/test_a.py", _NOTHING)], _SUITES)
