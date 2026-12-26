"""The ``photree gallery list-name-suggestions`` command."""

from pathlib import Path

import typer

from photree.album.id import format_album_external_id
from photree.album.naming import reconstruct_name
from photree.album.store.metadata import load_album_metadata
from photree.albums.batchcli.resolution import resolve_gallery_albums
from photree.clihelpers.console import err_console
from photree.clihelpers.options import (
    GALLERY_DIR_OPTION,
    OUTPUT_FILE_OPTION,
    OUTPUT_FORMAT_OPTION,
    OutputFormat,
)
from photree.clihelpers.resolution import format_gallery_flag, resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sink import write_csv, write_text
from photree.common.fs import relative_path
from photree.common.kebab import kebab
from photree.common.output.formatting import indent
from photree.foundation.gallery_metadata import resolve_name_rules
from photree.gallery.cli.app import app
from photree.gallery.suggestions.names import (
    NameSuggestion,
    NameSuggestionKind,
    suggest_names,
)

_CSV_HEADER = ("id", "path", "reasons", "series", "title", "location")


@app.command("list-name-suggestions")
def list_name_suggestions_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """
    List the album names worth a look, and what they could become.

    The names are compared with each other: a place or a title spelled two ways,
    a place followed by different endings, a series or a location that the title
    repeats. These are guesses, which no check fails on.

    The CSV holds the suggested series, title and location: remove the rows you
    disagree with, edit the others, and apply it with 'photree gallery
    rename-from-csv'.
    """
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    albums, _ = resolve_gallery_albums(resolved)
    suggestions = suggest_names(albums, resolve_name_rules(resolved))
    match output_format:
        case OutputFormat.CSV:
            write_csv(
                _CSV_HEADER,
                (_csv_row(s, resolved) for s in suggestions),
                output_file,
            )
        case OutputFormat.HUMAN if not suggestions:
            write_text(["No name suggestions."], output_file)
        case OutputFormat.HUMAN:
            write_text(
                [line for s in suggestions for line in _lines(s, resolved)],
                output_file,
            )
            flag = format_gallery_flag(resolved, cwd)
            err_console.print(
                f"\n{len(suggestions)} name suggestion(s). To apply those you agree "
                "with, run 'photree gallery list-name-suggestions --output csv "
                f"--file names.csv{flag}', edit the file, then run 'photree gallery "
                f"rename-from-csv names.csv{flag}'.",
                markup=False,
            )


def _reason(kind: NameSuggestionKind) -> str:
    match kind:
        case NameSuggestionKind.SPELLING:
            return "spelled another way in other albums"
        case NameSuggestionKind.LOCATION_ENDING:
            return "other albums end this location another way"
        case NameSuggestionKind.LONE_SERIES_AS_TITLE:
            return "the series repeats the title, and groups no other album"
        case NameSuggestionKind.TITLE_HOLDS_LOCATION:
            return "the title repeats the location"


def _lines(suggestion: NameSuggestion, gallery_dir: Path) -> list[str]:
    changed = suggestion.suggested != suggestion.current
    return [
        str(relative_path(suggestion.album, gallery_dir)),
        *([indent(f"→ {reconstruct_name(suggestion.suggested)}")] if changed else []),
        *(indent(_reason(kind)) for kind in suggestion.kinds),
    ]


def _csv_row(suggestion: NameSuggestion, gallery_dir: Path) -> list[str]:
    metadata = load_album_metadata(suggestion.album)
    name = suggestion.suggested
    return [
        format_album_external_id(metadata.id) if metadata is not None else "",
        str(relative_path(suggestion.album, gallery_dir)),
        ", ".join(kebab(kind) for kind in suggestion.kinds),
        name.series or "",
        name.title,
        name.location or "",
    ]
