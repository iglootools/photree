"""Typer options shared by the single-collection commands."""

from collections.abc import Iterable
from pathlib import Path
from typing import Annotated

import typer

from photree.album.people.groups import load_people_groups
from photree.clihelpers.paths import expand_user_path, expand_user_paths
from photree.clihelpers.usage import usage_error
from photree.collection.output import format_settings_error
from photree.collection.settings import SettingsError, load_era_id
from photree.collection.store.protocol import Thread
from photree.collection.themes.regions import load_regions
from photree.foundation.activity import Activity
from photree.foundation.gallery_metadata import find_gallery_dir
from photree.foundation.ids import CollectionId, RegionId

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


REGION_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--region",
        help=(
            "ID of a region the theme looks for, from 'photree gallery "
            "list-regions'. Repeat for several: one is enough. With --activity, "
            "both are needed. Themes only."
        ),
    ),
]

ADD_REGION_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--add-region",
        help="Region to add to those there (repeatable). Themes only.",
    ),
]

REMOVE_REGION_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--remove-region",
        help="Region to remove from those there (repeatable). Themes only.",
    ),
]

AND_ACTIVITY_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--and-activity",
        help=(
            "Activity an album or an event needs too, beside one of --activity. "
            "Repeat for several: one is enough. Themes only."
        ),
    ),
]

REMOVE_AND_ACTIVITY_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--remove-and-activity",
        help="Activity that --and-activity gave, to remove (repeatable).",
    ),
]

EXCLUDE_ACTIVITY_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--exclude-activity",
        help=(
            "Activity that leaves an album or an event out of what the theme looks "
            "for, even when only the event it is in has it (repeatable). Themes "
            "only."
        ),
    ),
]

UNEXCLUDE_ACTIVITY_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--unexclude-activity",
        help="Activity that --exclude-activity gave, to remove (repeatable).",
    ),
]

PEOPLE_AT_LEAST_OPTION = Annotated[
    int | None,
    typer.Option(
        "--people-at-least",
        min=0,
        help=(
            "How many people an album of the theme has: those it names, or the clear "
            "faces of one photo, whichever is more. With --activity or --region, both "
            "are needed. 0 for any number. Themes only."
        ),
    ),
]

GROUP_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--group",
        help=(
            "Name of a group of people, from 'photree gallery people group list', "
            "of whom an album of the theme has someone. Repeat for several: one is "
            "enough. With --activity or --region, both are needed. Themes only."
        ),
    ),
]

REMOVE_GROUP_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--remove-group",
        help="Group that --group gave, to remove (repeatable).",
    ),
]

GROUP_PEOPLE_AT_LEAST_OPTION = Annotated[
    int | None,
    typer.Option(
        "--group-people-at-least",
        min=1,
        help=(
            "How many people of the groups of --group, taken together, an album of "
            "the theme has: 1 unless given. Themes only."
        ),
    ),
]


ERA_OPTION = Annotated[
    list[Path] | None,
    typer.Option(
        "--era",
        help=(
            "Directory of an era that an album or an event of the theme starts "
            "during. Repeat for several: one is enough. Themes only."
        ),
        file_okay=False,
        callback=expand_user_paths(exists=True, file_okay=False),
    ),
]

REMOVE_ERA_OPTION = Annotated[
    list[Path] | None,
    typer.Option(
        "--remove-era",
        help="Era that --era gave, to remove (repeatable).",
        file_okay=False,
        callback=expand_user_paths(exists=True, file_okay=False),
    ),
]

EXCLUDE_ERA_OPTION = Annotated[
    list[Path] | None,
    typer.Option(
        "--exclude-era",
        help=(
            "Directory of an era whose albums and events are left out of what the "
            "theme looks for, such as the years lived in a place, to keep only the "
            "visits to it (repeatable). Themes only."
        ),
        file_okay=False,
        callback=expand_user_paths(exists=True, file_okay=False),
    ),
]

UNEXCLUDE_ERA_OPTION = Annotated[
    list[Path] | None,
    typer.Option(
        "--unexclude-era",
        help="Era that --exclude-era gave, to remove (repeatable).",
        file_okay=False,
        callback=expand_user_paths(exists=True, file_okay=False),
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


def require_known_regions(collection_dir: Path, region_ids: Iterable[RegionId]) -> None:
    """Exit 2 when the collection's gallery lacks one: its refresh would stop."""
    gallery_dir = find_gallery_dir(collection_dir)
    if gallery_dir is None:
        return
    wanted = tuple(region_ids)
    regions = load_regions(gallery_dir) if wanted else {}
    for region_id in wanted:
        if region_id not in regions:
            known = ", ".join(regions) or "none"
            msg = f"The gallery has no region '{region_id}'. It has: {known}."
            raise usage_error(msg, markup=False)


def require_known_groups(collection_dir: Path, names: Iterable[str]) -> None:
    """Exit 2 when the collection's gallery lacks a group: its refresh would stop."""
    gallery_dir = find_gallery_dir(collection_dir)
    if gallery_dir is None:
        return
    wanted = tuple(names)
    groups = [g.name for g in load_people_groups(gallery_dir)] if wanted else []
    for name in wanted:
        if name not in groups:
            known = ", ".join(groups) or "none"
            msg = f"The gallery has no group of people '{name}'. It has: {known}."
            raise usage_error(msg, markup=False)


def to_activities(given: Iterable[str] | None) -> tuple[Activity, ...]:
    """Return the activities *given* to a repeatable option, none without it."""
    return tuple(map(Activity, given or ()))


def to_region_ids(given: Iterable[str] | None) -> tuple[RegionId, ...]:
    """Return the IDs of regions *given* to a repeatable option, none without it."""
    return tuple(map(RegionId, given or ()))


def to_era_ids(given: Iterable[Path] | None) -> tuple[CollectionId, ...]:
    """
    Return the IDs of the eras at the directories *given*, none without the option.

    Raises :class:`SettingsError` when one holds no era.
    """
    return tuple(map(load_era_id, given or ()))


def settings_usage_error(error: SettingsError) -> typer.Exit:
    """Print why the settings given are refused, and return the exit to raise."""
    return usage_error(format_settings_error(error), markup=False)
