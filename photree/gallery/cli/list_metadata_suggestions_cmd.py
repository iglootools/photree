"""The ``photree gallery list-metadata-suggestions`` command."""

import typer

from photree.album.store.album_discovery import discover_gallery_albums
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
from photree.common.fs import relative_path
from photree.common.kebab import kebab
from photree.gallery.cli.app import app
from photree.gallery.suggestions.metadata import (
    LONG_ALBUM_DAYS,
    MetadataSuggestionKind,
    suggest_metadata,
)

_CSV_HEADER = ("path", "suggestion")

_TITLES = {
    MetadataSuggestionKind.NO_ACTIVITIES: "Without activities:",
    MetadataSuggestionKind.LONG_WITHOUT_KIND: (
        f"{LONG_ALBUM_DAYS} days or more, maybe miscellaneous:"
    ),
}


@app.command("list-metadata-suggestions")
def list_metadata_suggestions_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """
    List the albums whose activities or kind may be worth saying.

    Those are the albums without activities, of their own or of their GPS
    tracks, and the long ones that may be pictures only kept together. Saying
    the kind of an album, whichever it is, takes it off the list.
    """
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=runtime_of(ctx).cwd())
    suggestions = suggest_metadata(resolved, discover_gallery_albums(resolved))
    paths = {
        kind: [
            str(relative_path(s.album_dir, resolved))
            for s in suggestions
            if s.kind is kind
        ]
        for kind in MetadataSuggestionKind
    }
    match output_format:
        case OutputFormat.CSV:
            write_csv(
                _CSV_HEADER,
                (
                    [path, kebab(kind)]
                    for kind, found in paths.items()
                    for path in found
                ),
                output_file,
            )
        case OutputFormat.HUMAN if not suggestions:
            write_text(["No metadata suggestions."], output_file)
        case OutputFormat.HUMAN:
            write_text(
                [
                    line
                    for kind, found in paths.items()
                    if found
                    for line in (_TITLES[kind], *(f"  {path}" for path in found))
                ],
                output_file,
            )
            err_console.print(
                f"\n{len(suggestions)} suggestion(s). Run 'photree album metadata "
                "edit --album-dir <album>' to answer them one album at a time, or "
                "'photree album metadata set'.",
                markup=False,
            )
