"""The ``photree gallery list-activities`` command."""

import typer

from photree.clihelpers.console import err_console
from photree.clihelpers.options import (
    GALLERY_DIR_OPTION,
    OUTPUT_FILE_OPTION,
    OUTPUT_FORMAT_OPTION,
    OutputFormat,
)
from photree.clihelpers.progress import run_with_spinner
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sink import write_csv, write_text
from photree.gallery.activities import ActivityUse, list_activities
from photree.gallery.cli.app import app

_CSV_HEADER = ("activity", "albums", "events", "gps_tracks", "themes")


@app.command("list-activities")
def list_activities_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """
    List the activities in use, with what has each.

    Those are the albums, events and GPS tracks that have it, each counted on its
    own, and the themes whose filter names it. One that only a theme names may be
    misspelled.
    """
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=runtime_of(ctx).cwd())
    uses = run_with_spinner(
        "Reading the activities...",
        lambda: list_activities(resolved),
    )
    match output_format:
        case OutputFormat.CSV:
            write_csv(
                _CSV_HEADER,
                (
                    [
                        use.activity,
                        *map(str, (use.albums, use.events, use.gps_tracks)),
                        "; ".join(use.themes),
                    ]
                    for use in uses
                ),
                output_file,
            )
        case OutputFormat.HUMAN if not uses:
            write_text(["No activities."], output_file)
        case OutputFormat.HUMAN:
            write_text([_format_use(use) for use in uses], output_file)
            err_console.print(
                f"\n{len(uses)} activities. Run 'photree gallery rename-activity' "
                "to rename one, or merge it into another.",
                markup=False,
            )


def _format_use(use: ActivityUse) -> str:
    counts = ", ".join(
        f"{count} {what}(s)"
        for count, what in (
            (use.albums, "album"),
            (use.events, "event"),
            (use.gps_tracks, "GPS track"),
        )
        if count
    )
    themes = f"  themes: {', '.join(use.themes)}" if use.themes else ""
    return f"{use.activity}  ({counts or 'unused'}){themes}"
