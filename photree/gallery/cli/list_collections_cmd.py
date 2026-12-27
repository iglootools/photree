"""The ``photree gallery list-collections`` command."""

from pathlib import Path
from typing import Annotated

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
from photree.collection.naming import ParsedCollectionName, parse_collection_name
from photree.collection.output import format_member_origin, format_period
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import CollectionMetadata
from photree.common.fs import relative_path
from photree.common.output.formatting import indent
from photree.foundation.layout import COLLECTIONS_DIR
from photree.gallery.cli.app import app

_CSV_HEADER = [
    "id",
    "path",
    "date",
    "title",
    "location",
    "tags",
    "kind",
    "thread",
    "periods",
    "albums",
    "collections",
    "images",
    "videos",
    "members",
]


@app.command("list-collections")
def list_collections_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    metadata: Annotated[
        bool,
        typer.Option(
            "--metadata/--no-metadata",
            help="Show parsed collection metadata (default: enabled).",
        ),
    ] = True,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """List all collections in the gallery."""
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    collections = discover_collections(resolved / COLLECTIONS_DIR)

    match output_format, collections:
        case OutputFormat.CSV, []:
            # Keep stdout pure CSV: the notice goes to stderr. The header is
            # still written, so a script reading the CSV sees the columns.
            err_console.print("No collections found.")
            write_csv(_CSV_HEADER, [], output_file)
        case OutputFormat.HUMAN, []:
            typer.echo("No collections found.")
        case OutputFormat.CSV, _:
            rows = (_csv_row(col_dir, cwd) for col_dir in collections)
            write_csv(_CSV_HEADER, rows, output_file)
        case OutputFormat.HUMAN, _:
            lines = _text_lines(collections, cwd, show_metadata=metadata)
            write_text(lines, output_file)


def _member_counts(meta: CollectionMetadata | None) -> list[str]:
    return [
        str(count)
        for count in (
            [
                len(meta.albums),
                len(meta.collections),
                len(meta.images),
                len(meta.videos),
            ]
            if meta is not None
            else [0, 0, 0, 0]
        )
    ]


def _member_origin(col_dir: Path, meta: CollectionMetadata | None) -> str:
    return (
        format_member_origin(find_collection_kind(col_dir), meta)
        if meta is not None
        else ""
    )


def _periods(meta: CollectionMetadata | None) -> list[str]:
    periods = meta.periods if meta is not None else None
    return [format_period(period) for period in periods or []]


def _csv_row(col_dir: Path, cwd: Path) -> list[str]:
    meta = load_collection_metadata(col_dir)
    parsed = parse_collection_name(col_dir.name)
    return [
        format_collection_external_id(meta.id) if meta is not None else "",
        str(relative_path(col_dir, cwd)),
        parsed.date or "",
        parsed.title,
        parsed.location or "",
        "private" if parsed.private else "",
        find_collection_kind(col_dir) or "",
        (meta.thread or "") if meta is not None else "",
        ", ".join(_periods(meta)),
        *_member_counts(meta),
        _member_origin(col_dir, meta),
    ]


def _name_line(parsed: ParsedCollectionName) -> str:
    return ", ".join(
        [
            *([f"date={parsed.date}"] if parsed.date is not None else []),
            f"title={parsed.title}",
            *([f"location={parsed.location}"] if parsed.location is not None else []),
            *(["private"] if parsed.private else []),
        ],
    )


def _metadata_lines(col_dir: Path, meta: CollectionMetadata | None) -> list[str]:
    return (
        [
            f"id: {format_collection_external_id(meta.id)}",
            f"kind: {find_collection_kind(col_dir) or '(none)'}",
            *([f"thread: {meta.thread}"] if meta.thread is not None else []),
            *(f"period: {period}" for period in _periods(meta)),
        ]
        if meta is not None
        else ["id: (missing)"]
    )


def _member_count_parts(meta: CollectionMetadata | None) -> list[str]:
    return (
        [
            f"{label}={len(ids)}"
            for label, ids in (
                ("albums", meta.albums),
                ("collections", meta.collections),
                ("images", meta.images),
                ("videos", meta.videos),
            )
            if ids
        ]
        if meta is not None
        else []
    )


def _text_block(col_dir: Path, cwd: Path, *, show_metadata: bool) -> str:
    """Format the collection's path, then (optionally) its indented metadata."""
    if not show_metadata:
        return str(relative_path(col_dir, cwd))
    meta = load_collection_metadata(col_dir)
    counts = ", ".join(_member_count_parts(meta))
    origin = _member_origin(col_dir, meta)
    members = f"{origin} ({counts})" if origin and counts else origin or counts
    details = [
        *_metadata_lines(col_dir, meta),
        _name_line(parse_collection_name(col_dir.name)),
        *([f"members: {members}"] if members else []),
    ]
    return "\n".join([str(relative_path(col_dir, cwd)), *(indent(d) for d in details)])


def _text_lines(
    collections: list[Path],
    cwd: Path,
    *,
    show_metadata: bool,
) -> list[str]:
    return [
        f"Found {len(collections)} collection(s).",
        "",
        *(_text_block(c, cwd, show_metadata=show_metadata) for c in collections),
    ]
