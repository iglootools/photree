"""The ``photree gps-track show`` command."""

from pathlib import Path

import typer

from photree.clihelpers.console import err_console
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import indent
from photree.gps_track.cli.app import app
from photree.gps_track.cli.options import GPS_TRACK_DIR_OPTION
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.naming import ParsedGpsTrackName, parse_gps_track_name
from photree.gps_track.store.metadata import (
    gps_track_metadata_path,
    load_gps_track_metadata,
)
from photree.gps_track.store.protocol import GpsRecording, GpsTrackMetadata


def _format_recording(recording_id: str, recording: GpsRecording) -> str:
    original = (
        f" (imported from {recording.original_name})"
        if recording.original_name is not None
        else ""
    )
    external_id = format_gps_recording_external_id(recording_id)
    return f"{external_id}: {recording.file}{original}"


def _format_details(
    metadata: GpsTrackMetadata,
    parsed: ParsedGpsTrackName | None,
) -> list[str]:
    return [
        f"id: {format_gps_track_external_id(metadata.id)}",
        *([f"date: {parsed.date}"] if parsed is not None else []),
        *(
            [f"part: {parsed.part}"]
            if parsed is not None and parsed.part is not None
            else []
        ),
        *([f"title: {parsed.title}"] if parsed is not None and parsed.title else []),
        f"recordings: {len(metadata.recordings)}",
        *(indent(_format_recording(i, r)) for i, r in metadata.recordings.items()),
    ]


@app.command("show")
def show_cmd(
    ctx: typer.Context,
    gps_track_dir: GPS_TRACK_DIR_OPTION = Path(),
) -> None:
    """Display a GPS track's ID, its parsed name and its recordings."""
    cwd = runtime_of(ctx).cwd()
    metadata = load_gps_track_metadata(gps_track_dir)
    if metadata is None:
        err_console.print(
            "No GPS track metadata found: "
            f"{relative_path(gps_track_metadata_path(gps_track_dir), cwd)}\n"
            "Run 'photree gps-track init --gps-track-dir "
            f'"{relative_path(gps_track_dir, cwd)}"\' to initialize.',
            markup=False,
        )
        raise typer.Exit(code=1)
    parsed = parse_gps_track_name(gps_track_dir.resolve().name)
    typer.echo(f"GPS track: {relative_path(gps_track_dir, cwd)}")
    typer.echo(indent("\n".join(_format_details(metadata, parsed))))
