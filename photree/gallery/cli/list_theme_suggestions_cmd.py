"""The ``photree gallery list-theme-suggestions`` command."""

from pathlib import Path

import typer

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
from photree.gallery.cli.app import app
from photree.gallery.output import (
    THEME_SUGGESTIONS_HINT,
    format_member_id,
    format_theme_suggestions,
)
from photree.gallery.suggestions.themes import ThemeSuggestion, suggest_theme_members

_CSV_HEADER = ("id", "path", "theme_id", "theme_path")


@app.command("list-theme-suggestions")
def list_theme_suggestions_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """
    List the albums and events whose names have a suggestion word of a theme.

    What the theme holds already and what was declined for it are left out.
    These are guesses, which nothing adds by itself: a word in a title can mean
    something else.
    """
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    suggestions = suggest_theme_members(resolved)
    match output_format:
        case OutputFormat.CSV:
            write_csv(
                _CSV_HEADER,
                (_csv_row(s, resolved) for s in suggestions),
                output_file,
            )
        case OutputFormat.HUMAN if not suggestions:
            write_text(["No theme suggestions."], output_file)
        case OutputFormat.HUMAN:
            write_text(format_theme_suggestions(suggestions, resolved), output_file)
            err_console.print(
                f"\n{len(suggestions)} suggestion(s). {THEME_SUGGESTIONS_HINT}",
                markup=False,
            )


def _csv_row(suggestion: ThemeSuggestion, gallery_dir: Path) -> list[str]:
    return [
        format_member_id(suggestion),
        str(relative_path(suggestion.member, gallery_dir)),
        format_collection_external_id(suggestion.theme_id),
        str(relative_path(suggestion.theme, gallery_dir)),
    ]
