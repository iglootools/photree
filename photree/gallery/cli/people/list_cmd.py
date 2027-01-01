"""The ``photree gallery people list`` command."""

import typer

from photree.album.people.register import Person, load_people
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
from photree.gallery.cli.people.app import app
from photree.gallery.people.register import count_people

_CSV_HEADER = ("id", "name", "nicknames", "albums")


@app.command("list")
def list_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """
    List the people of the gallery, with how many albums each was in.

    They are those of the gallery's .photree/curated/people.yaml. An album says
    who was there in its own .photree/curated/people.yaml, by ID.
    """
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=runtime_of(ctx).cwd())
    people = sorted(load_people(resolved).values(), key=lambda p: p.name.casefold())
    counts = run_with_spinner(
        "Reading the albums...",
        lambda: count_people(discover_gallery_albums(resolved) if people else ()),
    )
    match output_format:
        case OutputFormat.CSV:
            write_csv(
                _CSV_HEADER,
                (
                    [p.id, p.name, "; ".join(p.nicknames), str(counts.get(p.id, 0))]
                    for p in people
                ),
                output_file,
            )
        case OutputFormat.HUMAN if not people:
            write_text(["No people."], output_file)
            err_console.print(
                "\nRun 'photree gallery people add' to add someone.",
                markup=False,
            )
        case OutputFormat.HUMAN:
            write_text(
                [_format_person(p, counts.get(p.id, 0)) for p in people],
                output_file,
            )


def _format_person(person: Person, albums: int) -> str:
    nicknames = f", or {', '.join(person.nicknames)}" if person.nicknames else ""
    return f"{person.id}  {person.name}{nicknames}  ({albums} album(s))"
