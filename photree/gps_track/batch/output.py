"""Human-readable rendering of what is done to the GPS tracks of a gallery."""

from pathlib import Path

from photree.common.fs import relative_path
from photree.common.output.formatting import CHECK, indent, markup_escape
from photree.gps_track.batch.cmd_handler import GpsTracksRefresh
from photree.gps_track.batch.importer import GpsImport
from photree.gps_track.id import format_gps_track_external_id
from photree.gps_track.output import format_gps_track_refresh
from photree.gps_track.recordings import RefreshStatus


def format_gps_import(done: GpsImport, cwd: Path) -> str:
    """Return the line saying which GPS track a file went into, or was in already."""
    track = (
        f"{relative_path(done.track_dir, cwd)} "
        f"({format_gps_track_external_id(done.track_id)})"
    )
    return (
        f"{relative_path(done.file, cwd)}: already in {track}"
        if done.is_known
        else f"{relative_path(done.file, cwd)} -> {track}"
    )


def format_gps_refresh_report(refresh: GpsTracksRefresh, cwd: Path) -> str:
    """Return a refresh's summary and the tracks not left unchanged, as Rich markup."""
    added = sum(
        len(r.files) for r in refresh.tracks if r.status is RefreshStatus.UPDATED
    )
    return "\n".join(
        [
            f"{len(refresh.tracks)} GPS track(s), {added} new recording(s)",
            *(
                indent(format_gps_track_refresh(r, cwd))
                for r in refresh.tracks
                if r.status is not RefreshStatus.UNCHANGED
            ),
            *(
                indent(
                    f"{CHECK} {markup_escape(relative_path(old, cwd))} -> "
                    f"{markup_escape(new.name)}",
                )
                for old, new in refresh.renames.items()
            ),
        ],
    )
