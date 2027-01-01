"""``albums list-media`` / ``gallery list-media`` wrapper."""

from dataclasses import dataclass
from pathlib import Path

import typer

from photree.album.batch.batchcli.resolution import format_album_name
from photree.album.id import (
    format_album_external_id,
    format_image_external_id,
    format_video_external_id,
)
from photree.album.store.media_metadata import (
    MediaMetadata,
    MediaSourceMediaMetadata,
    load_media_metadata,
)
from photree.album.store.media_source import MediaSourceName
from photree.album.store.metadata import load_album_metadata
from photree.clihelpers.console import err_console
from photree.clihelpers.options import OutputFormat
from photree.clihelpers.sink import write_csv, write_text
from photree.common.output.formatting import indent

_CSV_HEADER = ("album_id", "media_source", "type", "id", "key")


@dataclass(frozen=True)
class _AlbumMedia:
    name: str
    album_ext_id: str  # "" when the album has no ID
    media: MediaMetadata


def _load(
    albums: list[Path],
    display_base: Path | None,
    *,
    cwd: Path,
) -> list[_AlbumMedia]:
    """Albums that have media IDs, in order."""
    return [
        _AlbumMedia(
            format_album_name(album_dir, display_base, cwd),
            format_album_external_id(meta.id) if meta is not None else "",
            media,
        )
        for album_dir in albums
        for media in [load_media_metadata(album_dir)]
        if media is not None
        for meta in [load_album_metadata(album_dir)]
    ]


def _csv_rows(albums: list[_AlbumMedia]) -> list[list[str]]:
    return [
        [album.album_ext_id, source_name, kind, fmt(mid), key]
        for album in albums
        for source_name, source in album.media.media_sources.items()
        for kind, ids, fmt in (
            ("image", source.images, format_image_external_id),
            ("video", source.videos, format_video_external_id),
        )
        for mid, key in ids.items()
    ]


def _source_lines(
    source_name: MediaSourceName,
    source: MediaSourceMediaMetadata,
) -> list[str]:
    """Unindented lines for one media source (nested levels indented here)."""
    return [
        f"{source_name}:",
        *(
            line
            for label, ids, fmt in (
                ("images", source.images, format_image_external_id),
                ("videos", source.videos, format_video_external_id),
            )
            if ids
            for line in [
                indent(f"{label}:"),
                *(indent(f"{fmt(mid)}: {key}", 2) for mid, key in ids.items()),
            ]
        ),
    ]


def _text_lines(albums: list[_AlbumMedia]) -> list[str]:
    return [
        line
        for album in albums
        if album.media.media_sources
        for line in [
            album.name,
            *([indent(f"id: {album.album_ext_id}")] if album.album_ext_id else []),
            *(
                indent(source_line)
                for name, source in album.media.media_sources.items()
                for source_line in _source_lines(name, source)
            ),
        ]
    ]


def run_batch_list_media(
    albums: list[Path],
    display_base: Path | None,
    *,
    output_format: OutputFormat = OutputFormat.HUMAN,
    output_file: Path | None = None,
    cwd: Path,
) -> None:
    """
    Shared implementation for albums list-media / gallery list-media.

    *output_file* applies to both formats. A CSV always has its header row,
    even with no album, so a script reading it sees the columns.
    """
    loaded = _load(albums, display_base, cwd=cwd)
    match output_format, albums:
        case OutputFormat.HUMAN, []:
            typer.echo("No albums found.")
        case OutputFormat.CSV, []:
            # Keep stdout pure CSV: the notice goes to stderr.
            err_console.print("No albums found.")
            write_csv(_CSV_HEADER, [], output_file)
        case OutputFormat.CSV, _:
            write_csv(_CSV_HEADER, _csv_rows(loaded), output_file)
        case OutputFormat.HUMAN, _:
            write_text(_text_lines(loaded), output_file)
