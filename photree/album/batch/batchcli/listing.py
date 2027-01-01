"""``albums list`` / ``gallery list-albums`` wrapper."""

from pathlib import Path

import typer

from photree.album.batch.batchcli.resolution import format_album_name
from photree.album.batch.output import format_missing_ids_report
from photree.album.curating import CuratedState, load_curated_state
from photree.album.derived.exif_cache.summary import (
    AlbumPosition,
    CaptureSummary,
    load_capture_summary,
)
from photree.album.id import format_album_external_id
from photree.album.naming import ParsedAlbumName, parse_album_name
from photree.album.output import format_kind
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.metadata import load_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.clihelpers.console import err_console
from photree.clihelpers.options import OutputFormat
from photree.clihelpers.sink import write_csv, write_text
from photree.common.fs import relative_path
from photree.common.kebab import kebab
from photree.common.output.formatting import indent

_CSV_HEADER = (
    "id",
    "path",
    "date",
    "part",
    "series",
    "title",
    "location",
    "tags",
    "media_sources",
    "file_count",
    "first_capture",
    "last_capture",
    "located_count",
    "latitude",
    "longitude",
    "spread_km",
    "kind",
    "activities",
)
_CAPTURE_COLUMN_COUNT = 7


def _media_sources_desc(album_dir: Path) -> str:
    return ", ".join(
        f"{c.name} ({c.media_source_type})" for c in discover_media_sources(album_dir)
    )


def _target_options(albums: list[Path], display_base: Path | None, cwd: Path) -> str:
    """Return the options that point a suggested command at *albums*."""
    return (
        f'--dir "{relative_path(display_base, cwd)}"'
        if display_base is not None
        else " ".join(f'--album-dir "{relative_path(a, cwd)}"' for a in albums)
    )


def _load_captures(
    albums: list[Path],
    display_base: Path | None,
    cwd: Path,
) -> dict[Path, CaptureSummary | None]:
    """Load every album's capture summary, saying on stderr which lack one."""
    captures = {album: load_capture_summary(album) for album in albums}
    missing = [album for album, summary in captures.items() if summary is None]
    if missing:
        err_console.print(
            f"{len(missing)} album(s) have no up-to-date EXIF cache: their capture"
            " dates and positions are left out.\nRun 'photree albums refresh"
            f" {_target_options(missing, display_base, cwd)}' to build it.",
            markup=False,
        )
    return captures


def _require_ids(
    albums: list[Path],
    display_base: Path | None,
    cwd: Path,
) -> dict[Path, AlbumMetadata]:
    """Load every album's metadata, exiting with a fix suggestion if any lacks one."""
    metas = {album: load_album_metadata(album) for album in albums}
    found = {album: meta for album, meta in metas.items() if meta is not None}
    missing = [album for album in albums if album not in found]
    if missing:
        target = _target_options(missing, display_base, cwd)
        err_console.print(
            format_missing_ids_report(
                missing,
                f"photree albums fix --id {target}",
                cwd,
            ),
            markup=False,
        )
        raise typer.Exit(code=1)
    return found


def _capture_fields(captures: CaptureSummary | None) -> list[str]:
    """Return the capture columns, all empty without a usable EXIF cache."""
    if captures is None:
        return [""] * _CAPTURE_COLUMN_COUNT
    else:
        position = captures.position
        return [
            str(captures.file_count),
            captures.first.isoformat() if captures.first is not None else "",
            captures.last.isoformat() if captures.last is not None else "",
            str(captures.located_count),
            *(
                [
                    f"{position.center.latitude:.5f}",
                    f"{position.center.longitude:.5f}",
                    f"{position.spread_km:.1f}",
                ]
                if position is not None
                else ["", "", ""]
            ),
        ]


def _csv_row(
    album_dir: Path,
    meta: AlbumMetadata,
    name: str,
    captures: CaptureSummary | None,
) -> list[str]:
    parsed = parse_album_name(album_dir.name)
    fields = (
        [
            parsed.date,
            parsed.part or "",
            parsed.series or "",
            parsed.title,
            parsed.location or "",
            "private" if parsed.private else "",
        ]
        if parsed is not None
        else ["", "", "", album_dir.name, "", ""]
    )
    return [
        format_album_external_id(meta.id),
        name,
        *fields,
        _media_sources_desc(album_dir),
        *_capture_fields(captures),
        *_curated_fields(load_curated_state(album_dir)),
    ]


def _curated_fields(state: CuratedState) -> list[str]:
    """Return the columns of what the user says; the kind is empty when unsaid."""
    return [
        kebab(state.kind) if state.kind is not None else "",
        ", ".join(state.activities),
    ]


def _curated_details(state: CuratedState) -> list[str]:
    """Unindented lines of what the user says about an album, none when nothing."""
    return [
        *([f"kind: {format_kind(state.kind)}"] if state.kind is not None else []),
        *([f"activities: {', '.join(state.activities)}"] if state.activities else []),
    ]


def _parsed_summary(parsed: ParsedAlbumName) -> str:
    return ", ".join(
        [
            f"date={parsed.date}",
            *([f"part={parsed.part}"] if parsed.part is not None else []),
            *([f"series={parsed.series}"] if parsed.series is not None else []),
            f"title={parsed.title}",
            *([f"location={parsed.location}"] if parsed.location is not None else []),
            *(["private"] if parsed.private else []),
        ],
    )


def _format_position(position: AlbumPosition, captures: CaptureSummary) -> str:
    return (
        f"position: {position.center.latitude:.5f}, {position.center.longitude:.5f}"
        f" (within {position.spread_km:.1f} km,"
        f" {captures.located_count} of {captures.file_count} files located)"
    )


def _capture_details(captures: CaptureSummary) -> list[str]:
    """Unindented lines saying when and where an album was captured."""
    first, last, position = captures.first, captures.last, captures.position
    return [
        *(
            [f"captured: {first:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M}"]
            if first is not None and last is not None
            else []
        ),
        *([_format_position(position, captures)] if position is not None else []),
    ]


def _text_details(
    album_dir: Path,
    meta: AlbumMetadata,
    captures: CaptureSummary | None,
) -> list[str]:
    """Unindented metadata lines for one album."""
    parsed = parse_album_name(album_dir.name)
    ms_desc = _media_sources_desc(album_dir)
    return [
        f"id: {format_album_external_id(meta.id)}",
        _parsed_summary(parsed) if parsed is not None else "(name not parseable)",
        *([f"media sources: {ms_desc}"] if ms_desc else []),
        *(_capture_details(captures) if captures is not None else []),
        *_curated_details(load_curated_state(album_dir)),
    ]


def _text_lines(
    metas: dict[Path, AlbumMetadata],
    names: dict[Path, str],
    captures: dict[Path, CaptureSummary | None] | None,
) -> list[str]:
    """List the albums, with their details when *captures* is given."""
    return [
        f"Found {len(metas)} album(s).\n",
        *(
            line
            for album_dir, meta in metas.items()
            for line in [
                names[album_dir],
                *(
                    indent(d)
                    for d in (
                        _text_details(album_dir, meta, captures[album_dir])
                        if captures is not None
                        else []
                    )
                ),
            ]
        ),
    ]


def run_batch_list_albums(
    albums: list[Path],
    display_base: Path | None,
    *,
    metadata: bool = True,
    output_format: OutputFormat = OutputFormat.HUMAN,
    output_file: Path | None = None,
    cwd: Path,
) -> None:
    """
    Shared implementation for list-albums / albums list.

    *output_file* applies to both formats. A CSV always has its header row,
    even with no album, so a script reading it sees the columns.
    """
    metas = _require_ids(albums, display_base, cwd)
    names = {album: format_album_name(album, display_base, cwd) for album in albums}
    match output_format, albums:
        case OutputFormat.HUMAN, []:
            typer.echo("No albums found.")
        case OutputFormat.HUMAN, _:
            captures = _load_captures(albums, display_base, cwd) if metadata else None
            write_text(_text_lines(metas, names, captures), output_file)
        case OutputFormat.CSV, []:
            # Keep stdout pure CSV: the notice goes to stderr.
            err_console.print("No albums found.")
            write_csv(_CSV_HEADER, [], output_file)
        case OutputFormat.CSV, _:
            captures = _load_captures(albums, display_base, cwd)
            rows = (
                _csv_row(a, meta, names[a], captures[a]) for a, meta in metas.items()
            )
            write_csv(_CSV_HEADER, rows, output_file)
