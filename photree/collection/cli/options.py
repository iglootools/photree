"""Typer options shared by the single-collection commands."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.usage import usage_error
from photree.collection.era_settings import EraSettingsError
from photree.collection.output import format_era_settings_error

COLLECTION_DIR_OPTION = Annotated[
    Path,
    typer.Option(
        "--collection-dir",
        "-c",
        # Backward-compatible aliases: init/show/check/metadata set took the
        # collection directory as ``--dir/-d`` before adopting the project-wide
        # ``--collection-dir/-c`` convention. Kept so existing scripts keep
        # working; ``--dir`` is otherwise reserved for batch scan bases.
        "--dir",
        "-d",
        help="Collection directory.",
        file_okay=False,
        callback=expand_user_path(exists=True, file_okay=False),
    ),
]

THREAD_OPTION = Annotated[
    str | None,
    typer.Option(
        "--thread",
        help=(
            "What the era is about, such as place or work. Eras of one thread are "
            "shown together. Eras only."
        ),
    ),
]

PERIOD_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--period",
        help=(
            "When the era was, as DATES or DATES - Title: 2024-07--2024-09, or "
            "2024-07-- for one that has no end yet. Repeat for each period. Eras "
            "only."
        ),
    ),
]


def era_settings_usage_error(error: EraSettingsError) -> typer.Exit:
    """Print why the era settings given are refused, and return the exit to raise."""
    return usage_error(format_era_settings_error(error), markup=False)
