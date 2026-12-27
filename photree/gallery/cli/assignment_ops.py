"""The options of an import that say what its new albums belong to."""

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Annotated

import typer

from photree.album.id import InvalidExternalIdError
from photree.album.store.metadata import load_album_metadata
from photree.clihelpers.console import console, err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.usage import requires_option_error, usage_error
from photree.collection.event_joining import EventToJoin, read_events
from photree.collection.id import COLLECTION_ID_PREFIX, parse_collection_external_id
from photree.collection.output import format_theme_filter
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import CollectionKind, ThemeFilter
from photree.common.output.formatting import markup_escape
from photree.common.unicode import nfc
from photree.foundation.activity import Activity
from photree.foundation.ids import CollectionId
from photree.foundation.layout import COLLECTIONS_DIR, THEMES_DIR
from photree.foundation.metadata_io import read_or_none
from photree.gallery.import_plan import AlbumPlan, ImportAssignment
from photree.gallery.output import (
    THEME_SUGGESTIONS_HINT,
    format_joined_events,
    format_theme_suggestions,
)
from photree.gallery.theme_suggestions import suggest_theme_members
from photree.gps_track.links import load_album_activities

EVENT_OPTION = Annotated[
    str | None,
    typer.Option(
        "--event",
        help=(
            "Title or ID of the event to put every new album in, instead of the one "
            "of its series. 'Iceland/Glacier days' nests the second in the first. "
            "An event of that title at most a week away is used, else one is "
            "created. An ID, from 'photree gallery list-collections', is that event "
            "whatever its dates."
        ),
    ),
]

EVENT_ACTIVITY_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--event-activity",
        help=(
            "Activity to give the event of --event, the first of nested ones, such "
            "as trip (repeatable). The themes of that activity show the event."
        ),
    ),
]

THEME_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--theme",
        help=(
            "Name or ID of an existing theme without a filter, to add every new album "
            "to (repeatable). For one with a filter, use --activity."
        ),
    ),
]

ACTIVITY_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--activity",
        help=(
            "Activity to add to the curated/activities.yaml of every new album, "
            "such as hiking (repeatable). The themes of that activity show it."
        ),
    ),
]


def _titles_error() -> typer.Exit:
    return usage_error(
        "--event takes the title or ID of an event, or several different ones "
        "separated by '/'.",
    )


def _empty_activity_error(option: str) -> typer.Exit:
    return usage_error(f"{option} cannot be empty.")


def _activities_or_exit(
    given: Sequence[str] | None,
    option: str,
) -> tuple[Activity, ...]:
    """Return the activities *given* to *option*, each once; exit 2 on an empty one."""
    activities = tuple(dict.fromkeys(Activity(a.strip()) for a in given or ()))
    if not all(activities):
        raise _empty_activity_error(option)
    return activities


def _several_themes_error(name: str) -> typer.Exit:
    return usage_error(
        f"Several themes are named '{name}'. Give the ID of one, from 'photree "
        "gallery list-collections'.",
        markup=False,
    )


def _no_theme_error(name: str) -> typer.Exit:
    return usage_error(
        f"No theme is named '{name}'. See those there with 'photree gallery "
        "list-collections'.",
        markup=False,
    )


def _no_id_error(kind: CollectionKind, external_id: str) -> typer.Exit:
    return usage_error(
        f"No {kind} has the ID '{external_id}'. See those there with 'photree "
        "gallery list-collections'.",
        markup=False,
    )


def _is_id(value: str) -> bool:
    # Even one that is cut short: as a title, it would name a new event.
    return value.startswith(f"{COLLECTION_ID_PREFIX}_")


def _dir_of_id(external_id: str, dirs: Mapping[CollectionId, Path]) -> Path | None:
    """Return which of *dirs*, by ID, is that of *external_id*, if any is."""
    try:
        return dirs.get(parse_collection_external_id(external_id))
    except InvalidExternalIdError:
        return None


def _resolve_events_or_exit(
    given: tuple[str, ...],
    gallery_dir: Path,
) -> tuple[str | Path, ...]:
    """Replace each ID of *given* with its event's directory, and keep the titles."""
    if not any(_is_id(value) for value in given):
        return given
    dirs = {event.id: event.path for event in read_events(gallery_dir)}

    def resolve(value: str) -> str | Path:
        if not _is_id(value):
            return value
        event_dir = _dir_of_id(value, dirs)
        if event_dir is None:
            raise _no_id_error(CollectionKind.EVENT, value)
        return event_dir

    return tuple(resolve(value) for value in given)


def _resolve_theme_or_exit(given: str, gallery_dir: Path) -> Path:
    themes = discover_collections(gallery_dir / COLLECTIONS_DIR / THEMES_DIR)
    if _is_id(given):
        theme_dir = _dir_of_id(
            given,
            {
                theme.id: path
                for path in themes
                if (theme := read_or_none(load_collection_metadata, path)) is not None
            },
        )
        if theme_dir is None:
            raise _no_id_error(CollectionKind.THEME, given)
        return theme_dir
    name = nfc(given)
    match [path for path in themes if nfc(path.name) == name]:
        case [theme_dir]:
            # One that cannot be read is said to be so, instead of ignored.
            load_collection_metadata(theme_dir)
            return theme_dir
        case []:
            raise _no_theme_error(name)
        case _:
            raise _several_themes_error(name)


def _filtered_theme_error(name: str, theme_filter: ThemeFilter) -> typer.Exit:
    return usage_error(
        f"--theme does not take '{name}', a theme with a filter: it holds what the "
        f"filter matches: {format_theme_filter(theme_filter)}.\n"
        "Give the activity to the new albums with --activity, or to their event with "
        "--event-activity.",
        markup=False,
    )


def resolve_assignment_or_exit(
    event: str | None,
    themes: Sequence[str] | None,
    activities: Sequence[str] | None,
    gallery_dir: Path,
    *,
    event_activities: Sequence[str] | None = None,
) -> ImportAssignment:
    """Return what the options give every new album; exit 2 on one that is wrong."""
    titles = tuple(t.strip() for t in event.split("/")) if event is not None else ()
    if not all(titles) or len({nfc(t).casefold() for t in titles}) < len(titles):
        raise _titles_error()
    if event_activities is not None and not titles:
        raise requires_option_error(("--event-activity", "--event"))
    dirs = dict.fromkeys(
        _resolve_theme_or_exit(theme.strip(), gallery_dir) for theme in themes or ()
    )
    for theme_dir in dirs:
        theme = load_collection_metadata(theme_dir)
        if theme is not None and theme.filter is not None:
            raise _filtered_theme_error(theme_dir.name, theme.filter)
    return ImportAssignment(
        event=_resolve_events_or_exit(titles, gallery_dir),
        event_activities=_activities_or_exit(event_activities, "--event-activity"),
        themes=tuple(dirs),
        activities=_activities_or_exit(activities, "--activity"),
    )


def _is_known(activity: Activity, gallery_dir: Path, albums: Iterable[Path]) -> bool:
    """Whether a theme, an event or another album of the gallery has *activity*."""
    return any(
        activity in (metadata.activities or ())
        or (
            metadata.filter is not None
            and activity
            in (*metadata.filter.activities, *metadata.filter.and_activities)
        )
        for path in discover_collections(gallery_dir / COLLECTIONS_DIR)
        if (metadata := read_or_none(load_collection_metadata, path)) is not None
    ) or any(
        activity in types
        for types in load_album_activities(
            gallery_dir,
            {album: album for album in albums},
        ).values()
    )


def _event_activities(event: EventToJoin | None) -> tuple[Activity, ...]:
    return (
        (*event.activities, *_event_activities(event.within))
        if event is not None
        else ()
    )


def print_assignment(
    plans: Sequence[AlbumPlan],
    gallery_dir: Path,
    albums: Iterable[Path],
) -> None:
    """
    Print what the new albums of *plans* go into, and the activities they get.

    An activity that no theme, no event and none of the gallery's *albums* has may
    be misspelled, so it gets a warning.
    """
    themes = dict.fromkeys(theme.name for p in plans for theme in p.themes)
    activities = dict.fromkeys(a for p in plans for a in p.activities)
    of_events = dict.fromkeys(a for p in plans for a in _event_activities(p.event))
    blocks = [
        *([format_joined_events(plans)] if any(p.event for p in plans) else []),
        *(
            [f"Activities of the event: {markup_escape(', '.join(of_events))}"]
            if of_events
            else []
        ),
        *([f"Themes: {markup_escape(', '.join(themes))}"] if themes else []),
        *(
            [f"Activities: {markup_escape(', '.join(activities))}"]
            if activities
            else []
        ),
    ]
    if blocks:
        console.print("\n".join(blocks) + "\n")
    known = tuple(albums)
    for activity in dict.fromkeys((*of_events, *activities)):
        if not _is_known(activity, gallery_dir, known):
            err_console.print(
                f"No theme, event or other album has the activity '{activity}': "
                "check its spelling.\n",
                markup=False,
            )


def refresh_after_import(
    refresh: GalleryRefresh,
    gallery_dir: Path,
    albums: Sequence[Path],
) -> bool:
    """
    Refresh the gallery for *albums*, just imported; return whether it succeeded.

    Then print the themes that they, or the events they are in, may belong to.
    """
    refreshed = refresh.run(albums)
    if refreshed and refresh.enabled and not refresh.dry_run:
        ids = {m.id for a in albums if (m := load_album_metadata(a)) is not None}
        if suggestions := suggest_theme_members(gallery_dir, about=ids):
            typer.echo("\nThemes the new albums may belong to:")
            typer.echo("\n".join(format_theme_suggestions(suggestions, gallery_dir)))
            err_console.print(f"\n{THEME_SUGGESTIONS_HINT}", markup=False)
    return refreshed
