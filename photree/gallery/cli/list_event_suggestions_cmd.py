"""The ``photree gallery list-event-suggestions`` command."""

from itertools import groupby
from operator import attrgetter
from pathlib import Path

import typer

from photree.album.id import format_album_external_id
from photree.clihelpers.console import err_console
from photree.clihelpers.options import (
    GALLERY_DIR_OPTION,
    OUTPUT_FILE_OPTION,
    OUTPUT_FORMAT_OPTION,
    OutputFormat,
)
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sink import write_csv, write_text
from photree.collection.id import format_collection_external_id
from photree.common.fs import relative_path
from photree.common.output.formatting import indent
from photree.gallery.cli.app import app
from photree.gallery.event_suggestions import EventSuggestion, suggest_events

_CSV_HEADER = ("id", "path", "event_id", "event_path")


@app.command("list-event-suggestions")
def list_event_suggestions_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """
    List the albums that are in no event but fall within the dates of one.

    Each is listed with the shortest event that holds its dates. These are
    guesses, which no check fails on: an album can be taken during a trip and
    have nothing to do with it.
    """
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    suggestions = suggest_events(resolved)
    match output_format:
        case OutputFormat.CSV:
            write_csv(
                _CSV_HEADER,
                (_csv_row(s, resolved) for s in suggestions),
                output_file,
            )
        case OutputFormat.HUMAN if not suggestions:
            write_text(["No event suggestions."], output_file)
        case OutputFormat.HUMAN:
            write_text(_lines(suggestions, resolved), output_file)
            err_console.print(
                f"\n{len(suggestions)} album(s) in no event, within the dates of one. "
                "To add those that belong to it, list them in the event's "
                "to-import.csv, then run 'photree collection import -c <event>'.",
                markup=False,
            )


def _lines(suggestions: tuple[EventSuggestion, ...], gallery_dir: Path) -> list[str]:
    return [
        line
        for event, group in groupby(suggestions, key=attrgetter("event"))
        for line in (
            str(relative_path(event, gallery_dir)),
            *(indent(s.album.name) for s in group),
        )
    ]


def _csv_row(suggestion: EventSuggestion, gallery_dir: Path) -> list[str]:
    return [
        format_album_external_id(suggestion.album_id),
        str(relative_path(suggestion.album, gallery_dir)),
        format_collection_external_id(suggestion.event_id),
        str(relative_path(suggestion.event, gallery_dir)),
    ]
