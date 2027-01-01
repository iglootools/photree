"""The ``photree gallery people group list`` command."""

import typer

from photree.album.people.groups import load_people_groups, people_groups_path
from photree.album.people.register import load_album_people
from photree.album.store.album_discovery import discover_gallery_albums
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
from photree.common.fs import relative_path
from photree.foundation.metadata_io import read_or_none
from photree.gallery.cli.people.group.app import app
from photree.gallery.people.groups import find_group_albums

_CSV_HEADER = ("name", "people", "at-least", "albums")


@app.command("list")
def list_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """
    List the groups of people of the gallery, with how many albums each has.

    They are those of the gallery's .photree/curated/people-groups.yaml. An
    album is a group's when enough of its people were there: its at-least, 3
    unless it says otherwise.
    """
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    groups = load_people_groups(resolved)
    albums = run_with_spinner(
        "Reading the albums...",
        lambda: find_group_albums(
            groups,
            {
                album: read_or_none(load_album_people, album) or ()
                for album in (discover_gallery_albums(resolved) if groups else ())
            },
        ),
    )
    match output_format:
        case OutputFormat.CSV:
            write_csv(
                _CSV_HEADER,
                (
                    [
                        g.name,
                        str(len(g.people)),
                        str(g.at_least),
                        str(len(albums[g.name])),
                    ]
                    for g in groups
                ),
                output_file,
            )
        case OutputFormat.HUMAN if not groups:
            write_text(["No groups."], output_file)
            err_console.print(
                f"\nAdd them to {relative_path(people_groups_path(resolved), cwd)}, "
                "each with a name and the IDs of its people.",
                markup=False,
            )
        case OutputFormat.HUMAN:
            write_text(
                [
                    f"{g.name}  ({len(g.people)} people, at least {g.at_least} "
                    f"in {len(albums[g.name])} album(s))"
                    for g in groups
                ],
                output_file,
            )
