"""The ``photree album show`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.cli.app import app
from photree.album.cli.media_source_conflict import exit_on_media_source_conflict
from photree.album.curating import CuratedState, load_curated_state
from photree.album.id import format_album_external_id
from photree.album.naming import ParsedAlbumName, parse_album_name
from photree.album.output import format_kind
from photree.album.people.register import load_album_people, load_people
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.metadata import load_album_metadata
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import indent
from photree.foundation.gallery_metadata import find_gallery_dir


@app.command("show")
def show_cmd(
    ctx: typer.Context,
    album_dir: Annotated[
        Path,
        typer.Option(
            "--album-dir",
            "-a",
            help="Album directory.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = Path(),
) -> None:
    """Display album metadata, parsed name, kind, activities and people."""
    cwd = runtime_of(ctx).cwd()
    metadata = load_album_metadata(album_dir)
    with exit_on_media_source_conflict(cwd):
        media_sources = discover_media_sources(album_dir)

    typer.echo(f"Album: {relative_path(album_dir, cwd)}")
    details = [
        f"directory: {album_dir.name}",
        f"id: {format_album_external_id(metadata.id)}"
        if metadata is not None
        else "id: (missing)",
        *_name_lines(parse_album_name(album_dir.name)),
        *(
            [
                "media sources: "
                + ", ".join(f"{c.name} ({c.media_source_type})" for c in media_sources),
            ]
            if media_sources
            else []
        ),
        *_curated_lines(load_curated_state(album_dir)),
        f"people: {', '.join(_find_names(album_dir)) or '(none)'}",
    ]
    typer.echo(indent("\n".join(details)))


def _curated_lines(state: CuratedState) -> list[str]:
    """Return a ``key: value`` line for each thing the user says about the album."""
    return [
        f"kind: {format_kind(state.kind)}",
        f"activities: {', '.join(state.activities) or '(none)'}",
    ]


def _find_names(album_dir: Path) -> list[str]:
    """Return who was in the album: the ID of someone its gallery does not have."""
    ids = load_album_people(album_dir)
    gallery_dir = find_gallery_dir(album_dir.resolve()) if ids else None
    known = load_people(gallery_dir) if gallery_dir is not None else {}
    return [known[i].name if i in known else i for i in ids]


def _name_lines(parsed: ParsedAlbumName | None) -> list[str]:
    """Unindented ``key: value`` lines for the parsed album name."""
    if parsed is None:
        return ["(name not parseable)"]
    return [
        f"date: {parsed.date}",
        *([f"part: {parsed.part}"] if parsed.part is not None else []),
        *([f"series: {parsed.series}"] if parsed.series is not None else []),
        f"title: {parsed.title}",
        *([f"location: {parsed.location}"] if parsed.location is not None else []),
        *(["private: yes"] if parsed.private else []),
    ]
