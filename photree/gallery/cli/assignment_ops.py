"""The options of an import that say what its new albums belong to."""

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Annotated

import typer

from photree.album.store.curated import load_activity_types
from photree.album.store.metadata import load_album_metadata
from photree.clihelpers.console import console, err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.usage import usage_error
from photree.collection.store.metadata import load_collection_metadata
from photree.common.output.formatting import markup_escape
from photree.common.unicode import nfc
from photree.foundation.layout import COLLECTIONS_DIR, THEMES_DIR
from photree.foundation.metadata_io import read_or_none
from photree.gallery.import_plan import AlbumPlan, ImportAssignment
from photree.gallery.output import (
    THEME_SUGGESTIONS_HINT,
    format_joined_events,
    format_theme_suggestions,
)
from photree.gallery.theme_suggestions import suggest_theme_members

EVENT_OPTION = Annotated[
    str | None,
    typer.Option(
        "--event",
        help=(
            "Title of the event to put every new album in, instead of the one of "
            "its series. 'Iceland/Glacier days' nests the second in the first. An "
            "event of that title at most a week away is used, else one is created."
        ),
    ),
]

THEME_OPTION = Annotated[
    list[str] | None,
    typer.Option(
        "--theme",
        help="Name of an existing theme to add every new album to (repeatable).",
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
        "--event takes the title of an event, or several different ones separated "
        "by '/'.",
    )


def _empty_activity_error() -> typer.Exit:
    return usage_error("--activity cannot be empty.")


def _no_theme_error(name: str) -> typer.Exit:
    return usage_error(
        f"No theme is named '{name}'. See those there with 'photree gallery "
        "list-collections'.",
        markup=False,
    )


def resolve_assignment_or_exit(
    event: str | None,
    themes: Sequence[str] | None,
    activities: Sequence[str] | None,
    gallery_dir: Path,
) -> ImportAssignment:
    """Return what the options give every new album; exit 2 on one that is wrong."""
    titles = tuple(t.strip() for t in event.split("/")) if event is not None else ()
    if not all(titles) or len({nfc(t).casefold() for t in titles}) < len(titles):
        raise _titles_error()
    given = tuple(dict.fromkeys(a.strip() for a in activities or ()))
    if not all(given):
        raise _empty_activity_error()
    root = gallery_dir / COLLECTIONS_DIR / THEMES_DIR
    dirs = tuple(dict.fromkeys(root / nfc(name.strip()) for name in themes or ()))
    for theme_dir in dirs:
        if theme_dir.parent != root or load_collection_metadata(theme_dir) is None:
            raise _no_theme_error(theme_dir.name)
    return ImportAssignment(titles, dirs, given)


def _is_known(activity: str, gallery_dir: Path, albums: Iterable[Path]) -> bool:
    """Whether a theme or another album of the gallery has *activity*."""
    return any(
        theme.filter is not None and activity in theme.filter.activities
        for path in (gallery_dir / COLLECTIONS_DIR / THEMES_DIR).glob("*")
        if (theme := read_or_none(load_collection_metadata, path)) is not None
    ) or any(activity in load_activity_types(album) for album in albums)


def print_assignment(
    plans: Sequence[AlbumPlan],
    gallery_dir: Path,
    albums: Iterable[Path],
) -> None:
    """
    Print what the new albums of *plans* go into, and the activities they get.

    An activity that neither a theme nor one of the gallery's *albums* has may be
    misspelled, so it gets a warning.
    """
    themes = dict.fromkeys(theme.name for p in plans for theme in p.themes)
    activities = dict.fromkeys(a for p in plans for a in p.activities)
    blocks = [
        *([format_joined_events(plans)] if any(p.event for p in plans) else []),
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
    for activity in activities:
        if not _is_known(activity, gallery_dir, known):
            err_console.print(
                f"No theme or other album has the activity '{activity}': check its "
                "spelling.\n",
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
