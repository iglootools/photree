"""
File the recordings staged in the albums of a gallery, and link the albums to them.

The user puts the recordings of an outing in ``to-import-gps-tracks/`` of an album
that shows it. Where the files are is what links them: nothing is guessed from
their times.

What was done is written on the event of the album's series too, once: a theme then
shows the whole outing, and not only the albums of the day that was recorded.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from photree.album.gps_links import (
    add_gps_links,
    find_link_obstacle,
    load_linked_gps_tracks,
)
from photree.album.naming import parse_album_name
from photree.album.staging import GPS_IMPORT_DIR
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.metadata import load_album_metadata
from photree.collection.events.joining import (
    add_event_activities,
    find_series_event,
    read_events,
)
from photree.collection.store.metadata import load_collection_metadata
from photree.common.filechanges import delete_path
from photree.dates import is_day_precision
from photree.foundation.activity import Activity
from photree.foundation.curated_text import CuratedLayoutError
from photree.foundation.ids import ExternalId
from photree.foundation.metadata_io import InvalidMetadataError, read_or_none
from photree.foundation.name_rules import normalize_text
from photree.gps_track.batch.importer import (
    GpsImport,
    carry_out_gps_import,
    planned_gps_import,
)
from photree.gps_track.id import format_gps_track_external_id
from photree.gps_track.parsing.protocol import RecordingError

_WALK = Activity("walk")


@dataclass(frozen=True)
class GpsIntake:
    """What filing the staged recordings does, and what is left where it is."""

    imports: tuple[GpsImport, ...] = ()
    links: Mapping[Path, tuple[ExternalId, ...]] = field(default_factory=dict)
    """The IDs of the GPS tracks each album gets a link to, by its directory."""

    event_activities: Mapping[Path, tuple[Activity, ...]] = field(default_factory=dict)
    """The activities each event gets, by its directory."""

    refused: tuple[RecordingError, ...] = ()
    obstacles: tuple[InvalidMetadataError | CuratedLayoutError, ...] = ()
    """The curated files no link can be added to: what is staged for them stays."""

    @property
    def success(self) -> bool:
        """Whether every staged file was filed."""
        return not self.refused and not self.obstacles


def find_staged_recordings(album_dir: Path) -> tuple[Path, ...]:
    """Return every visible file of the album's ``to-import-gps-tracks/``."""
    staging = album_dir / GPS_IMPORT_DIR
    return tuple(
        path
        for path in sorted(staging.rglob("*"))
        if path.is_file()
        and not any(p.startswith(".") for p in path.relative_to(staging).parts)
    )


def _series_day(album_name: str) -> tuple[str, str] | None:
    """Return the series and the day of an album that has both."""
    parsed = parse_album_name(album_name)
    return (
        (normalize_text(parsed.series), parsed.date)
        if parsed is not None
        and parsed.series is not None
        and is_day_precision(parsed.date)
        else None
    )


def find_same_outing(album_name: str, albums: Iterable[Path]) -> tuple[Path, ...]:
    """Return those of *albums* that are of the same series, on the same day."""
    wanted = _series_day(album_name)
    return (
        tuple(album for album in albums if _series_day(album.name) == wanted)
        if wanted is not None
        else ()
    )


def _find_event_activities(
    gallery_dir: Path,
    linked: Iterable[tuple[Path, GpsImport]],
) -> dict[Path, tuple[Activity, ...]]:
    """
    Return the activities that each event lacks, of the tracks its albums get.

    *linked* pairs the albums with what they are linked to. A walk is left out: a
    watch records the one to a restaurant too, which says nothing of a trip.
    """
    events = read_events(gallery_dir)
    done = [
        (event, activity)
        for album, track in linked
        for metadata in [read_or_none(load_album_metadata, album)]
        if metadata is not None
        for event in [find_series_event(album.name, metadata.id, events)]
        if event is not None
        for activity in track.activities
        if activity != _WALK
    ]
    return {
        event: missing
        for event in dict.fromkeys(event for event, _ in done)
        for metadata in [load_collection_metadata(event)]
        if metadata is not None
        for missing in [
            tuple(
                dict.fromkeys(
                    activity
                    for of, activity in done
                    if of == event and activity not in (metadata.activities or ())
                ),
            ),
        ]
        if missing
    }


def take_in_recordings(gallery_dir: Path, *, dry_run: bool = False) -> GpsIntake:
    """
    Move the staged recordings into GPS tracks, and link the albums to those.

    An album's recordings are linked to it, and to the other albums of its series
    on the same day. One the gallery has already only gets the links it lacks. The
    event of the series gets what was done. A file that is no recording stays where
    it is.
    """
    albums = discover_gallery_albums(gallery_dir)
    staged = {a: files for a in albums if (files := find_staged_recordings(a))}
    if not staged:
        return GpsIntake()
    outings = {
        album: tuple(dict.fromkeys((album, *find_same_outing(album.name, albums))))
        for album in staged
    }
    obstacles = {
        album: obstacle
        for album in dict.fromkeys(a for outing in outings.values() for a in outing)
        if (obstacle := find_link_obstacle(album)) is not None
    }
    staged_for = {
        file: outing
        for album, outing in outings.items()
        if obstacles.keys().isdisjoint(outing)
        for file in staged[album]
    }
    linked = load_linked_gps_tracks(
        gallery_dir,
        {str(album): album for outing in staged_for.values() for album in outing},
    )
    with planned_gps_import(tuple(staged_for), gallery_dir) as plan:
        new_links = [
            (album, done)
            for done in plan.imports
            for album in staged_for[done.file]
            if done.track_dir not in linked.get(str(album), ())
        ]
        links = {
            album: tuple(
                dict.fromkeys(
                    format_gps_track_external_id(done.track_id)
                    for a, done in new_links
                    if a == album
                ),
            )
            for album in dict.fromkeys(a for a, _ in new_links)
        }
        event_activities = _find_event_activities(gallery_dir, new_links)
        if not dry_run:
            carry_out_gps_import(plan)
            for album, ids in links.items():
                add_gps_links(album, ids)
            for event, activities in event_activities.items():
                if (metadata := load_collection_metadata(event)) is not None:
                    add_event_activities(event, metadata, activities)
            for file in dict.fromkeys(done.file for done in plan.imports):
                delete_path(file)
            for album in staged:
                if not find_staged_recordings(album):
                    delete_path(album / GPS_IMPORT_DIR)
    return GpsIntake(
        plan.imports,
        links,
        event_activities,
        plan.refused,
        tuple(obstacles.values()),
    )
