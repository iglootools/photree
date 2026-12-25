"""Typer options shared by the single GPS track commands."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.paths import expand_user_path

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
