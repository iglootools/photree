"""Initialize and refresh every GPS track of a gallery."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from photree.common.filechanges import rename_path
from photree.common.journal import item_done, undone_on_failure
from photree.gps_track.naming import (
    choose_free_name,
    compute_gps_track_name,
    is_named,
)
from photree.gps_track.recordings import (
    GpsTrackRefresh,
    RefreshStatus,
    init_gps_track,
    plan_gps_track_refresh,
    refresh_gps_track,
)
from photree.gps_track.store.discovery import discover_gps_tracks


@dataclass(frozen=True)
class GpsTracksRefresh:
    """What a refresh does to each GPS track of a gallery, then to their names."""

    tracks: tuple[GpsTrackRefresh, ...]
    renames: Mapping[Path, Path]
    """The new path of each track not named after its recordings, by its path."""


def _plan_renames(refreshes: Sequence[GpsTrackRefresh]) -> dict[Path, Path]:
    names = {
        r.gps_track_dir: compute_gps_track_name(r.metadata)
        for r in refreshes
        if r.metadata is not None
    }
    taken = {r.gps_track_dir.name for r in refreshes}
    renames: dict[Path, Path] = {}
    for path, expected in names.items():
        if expected is not None and not is_named(path.name, expected):
            name = choose_free_name(expected, taken)
            taken.add(name)
            renames[path] = path.with_name(name)
    return renames


def refresh_gps_tracks(gallery_dir: Path, *, dry_run: bool = False) -> GpsTracksRefresh:
    """
    Give an ID to each new file of the gallery's GPS tracks, and read it.

    Then name after its recordings each track that is not.
    """
    tracks = tuple(
        refresh_gps_track(d, dry_run=dry_run) for d in discover_gps_tracks(gallery_dir)
    )
    renames = _plan_renames(tracks)
    if not dry_run:
        for path, new_path in renames.items():
            rename_path(path, new_path)
    return GpsTracksRefresh(tracks, renames)


def init_gps_tracks(gallery_dir: Path, *, dry_run: bool = False) -> tuple[Path, ...]:
    """
    Give an ID to the gallery's GPS tracks that have none, and return those tracks.

    A track whose metadata is unusable is left to the check to report.
    """
    pending = tuple(
        d
        for d in discover_gps_tracks(gallery_dir)
        if plan_gps_track_refresh(d).status is RefreshStatus.NOT_INITIALIZED
    )
    if not dry_run:
        for gps_track_dir in pending:
            with undone_on_failure():
                init_gps_track(gps_track_dir)
            item_done(str(gps_track_dir))
    return pending
