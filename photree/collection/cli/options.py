"""Typer options shared by the single-collection commands."""

from collections.abc import Iterable
from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.usage import usage_error
from photree.collection.output import format_settings_error
from photree.collection.settings import SettingsError
from photree.collection.store.protocol import Thread
from photree.foundation.activity import Activity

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
    Thread | None,
    typer.Option(
        "--thread",
        help=(
            "What the era is about. Eras of one thread are shown together. Eras only."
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


ACTIVITY_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--activity",
        help=(
            "What the event was as a whole, such as trip, or an activity the theme "
            "looks for among those of the albums and events. Repeat for several: "
            "one is enough for a theme. Events and themes only."
        ),
    ),
]


SUGGESTION_WORD_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--suggestion-word",
        help=(
            "Word, or several in a row, of the names 'photree gallery "
            "list-theme-suggestions' lists for the theme. It adds nothing to the "
            "theme. Repeat for several: one is enough. Themes only."
        ),
    ),
]

ADD_ACTIVITY_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--add-activity",
        help="Activity to add to those there (repeatable). Events and themes only.",
    ),
]

REMOVE_ACTIVITY_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--remove-activity",
        help=(
            "Activity to remove from those there (repeatable). Events and themes only."
        ),
    ),
]

ADD_SUGGESTION_WORD_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--add-suggestion-word",
        help="Suggestion word to add to those there (repeatable). Themes only.",
    ),
]

REMOVE_SUGGESTION_WORD_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--remove-suggestion-word",
        help="Suggestion word to remove (repeatable). Themes only.",
    ),
]


DISCARD_LIST_OPTION = Annotated[
    bool,
    typer.Option(
        "--discard-list",
        help=(
            "Drop the albums and events the theme lists by hand, so that its filter "
            "alone fills it. Themes only."
        ),
    ),
]


OF_OPTION = Annotated[
    Path | None,
    typer.Option(
        "--of",
        help=(
            "Directory of the event, era or theme the selection shows the best of. "
            "The selection is shown inside it too. Selections only."
        ),
        file_okay=False,
        callback=expand_user_path(exists=True, file_okay=False),
    ),
]

OF_PERIOD_OPTION = Annotated[
    str | None,
    typer.Option(
        "--of-period",
        help="Title of the one period of the era given with --of. Selections only.",
    ),
]


def to_activities(given: Iterable[str] | None) -> tuple[Activity, ...]:
    """Return the activities *given* to a repeatable option, none without it."""
    return tuple(map(Activity, given or ()))


def settings_usage_error(error: SettingsError) -> typer.Exit:
    """Print why the settings given are refused, and return the exit to raise."""
    return usage_error(format_settings_error(error), markup=False)
