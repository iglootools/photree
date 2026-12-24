from pathlib import Path

import pytest

from photree.gallery.cli.check_output import format_temp_files

_CWD = Path("/gallery")


@pytest.mark.parametrize(
    ("fatal_warnings", "icon"),
    [(False, "[dark_orange]⚠[/dark_orange]"), (True, "[red]✗[/red]")],
)
def test_temp_file_is_a_warning_unless_warnings_are_fatal(
    *,
    fatal_warnings: bool,
    icon: str,
) -> None:
    temp_file = _CWD / ".photree" / ".gallery.yaml.tmp"

    assert format_temp_files(
        [temp_file],
        _CWD,
        fatal_warnings=fatal_warnings,
    ).splitlines() == [
        (
            f"{icon} .photree/.gallery.yaml.tmp: "
            "a temporary file an interrupted write left"
        ),
        "    Delete it: photree never reads it, and the next write replaces it.",
    ]
