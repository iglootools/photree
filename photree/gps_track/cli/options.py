"""Typer options shared by the single GPS track commands."""

import re
from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.usage import usage_error
from photree.gps_track.store.protocol import SOURCE_NAME_PATTERN

GPS_TRACK_DIR_OPTION = Annotated[
    Path,
    typer.Option(
        "--gps-track-dir",
        "-t",
        help="GPS track directory.",
        file_okay=False,
        callback=expand_user_path(exists=True, file_okay=False),
    ),
]


def _check_source(source: str | None) -> str | None:
    if source is not None and re.match(SOURCE_NAME_PATTERN, source) is None:
        message = f'--source "{source}" is not a kebab-case name, such as oregon-550.'
        raise usage_error(message, markup=False)
    return source


SOURCE_OPTION = typer.Option(
    "--source",
    help="Device or app the recording is from, such as oregon-550.",
    callback=_check_source,
)
