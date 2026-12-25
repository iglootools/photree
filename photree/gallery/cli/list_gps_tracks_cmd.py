"""The ``photree gallery list-gps-tracks`` command."""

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
from photree.common.fs import relative_path
from photree.common.output.formatting import indent
from photree.gallery.cli.app import app
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.naming import parse_gps_track_name
from photree.gps_track.store.discovery import discover_gps_tracks
from photree.gps_track.store.metadata import load_gps_track_metadata

_CSV_HEADER = [
    "id",
    "path",
    "date",
    "part",
    "title",
    "recording_id",
    "file",
    "original_name",
]


@app.command("list-gps-tracks")
def list_gps_tracks_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """List all GPS tracks in the gallery, and their recordings (one CSV row each)."""
    cwd = runtime_of(ctx).cwd()
    tracks = discover_gps_tracks(resolve_gallery_or_exit(gallery_dir, cwd=cwd))
    match output_format:
        case OutputFormat.CSV:
            if not tracks:
                err_console.print("No GPS tracks found.")
            rows = (row for d in tracks for row in _csv_rows(d, cwd))
            write_csv(_CSV_HEADER, rows, output_file)
        case OutputFormat.HUMAN:
            write_text(
                [
                    f"Found {len(tracks)} GPS track(s).",
                    *(line for d in tracks for line in ("", *_text_lines(d, cwd))),
                ],
                output_file,
            )


def _csv_rows(gps_track_dir: Path, cwd: Path) -> list[list[str]]:
    metadata = load_gps_track_metadata(gps_track_dir)
    parsed = parse_gps_track_name(gps_track_dir.name)
    track = [
        format_gps_track_external_id(metadata.id) if metadata is not None else "",
        str(relative_path(gps_track_dir, cwd)),
        *(
            [parsed.date, parsed.part or "", parsed.title]
            if parsed is not None
            else ["", "", ""]
        ),
    ]
    recordings = metadata.recordings if metadata is not None else {}
    return [
        [
            *track,
            format_gps_recording_external_id(recording_id),
            recording.file,
            recording.original_name or "",
        ]
        for recording_id, recording in recordings.items()
    ] or [[*track, "", "", ""]]


def _text_lines(gps_track_dir: Path, cwd: Path) -> list[str]:
    metadata = load_gps_track_metadata(gps_track_dir)
    return [
        str(relative_path(gps_track_dir, cwd)),
        *(
            [
                indent(f"id: {format_gps_track_external_id(metadata.id)}"),
                *(
                    indent(f"{r.file}: {format_gps_recording_external_id(i)}")
                    for i, r in metadata.recordings.items()
                ),
            ]
            if metadata is not None
            else [indent("id: (missing)")]
        ),
    ]
