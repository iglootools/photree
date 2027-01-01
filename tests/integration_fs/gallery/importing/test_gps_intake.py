"""Filing the recordings staged in the albums of a gallery, and linking them."""

from datetime import timedelta
from pathlib import Path

import pytest

from photree.album.gps_links import parse_gps_links
from photree.album.staging import GPS_IMPORT_DIR
from photree.album.store.curated import activities_path
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.foundation.curated_text import CuratedLayoutError
from photree.foundation.metadata_io import load_yaml_mapping
from photree.gallery.importing.gps_intake import take_in_recordings
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.store.discovery import discover_gps_tracks
from photree.gps_track.store.metadata import (
    load_gps_track_metadata,
    save_gps_track_metadata,
)
from tests.testkit import (
    HIKE_START,
    make_event,
    make_gallery,
    make_gallery_album,
    make_gps_track,
    tree_snapshot,
    write_file,
    write_recording,
)


def _links(album_dir: Path) -> tuple[str, ...]:
    return parse_gps_links(load_yaml_mapping(activities_path(album_dir)) or {})


def _track_ids(gallery: Path) -> set[str]:
    return {
        format_gps_track_external_id(metadata.id)
        for track in discover_gps_tracks(gallery)
        if (metadata := load_gps_track_metadata(track)) is not None
    }


class TestTakeInRecordings:
    def test_links_the_albums_of_the_series_on_the_day(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        ride, _ = make_gallery_album(gallery, "2024-07-14 - 01 - Lake trip - Ride")
        hike, _ = make_gallery_album(gallery, "2024-07-14 - 02 - Lake trip - Hike")
        others = [
            make_gallery_album(gallery, name)[0]
            for name in (
                "2024-07-15 - Lake trip - Breakfast",
                "2024-07-14 - 03 - Town - Dinner",
                "2024-07-14 - 04 - Fireworks",
            )
        ]
        write_recording(ride / GPS_IMPORT_DIR / "ride.gpx")
        later = HIKE_START + timedelta(hours=3)
        write_recording(hike / GPS_IMPORT_DIR / "from watch/hike.fit", later)
        write_file(hike / GPS_IMPORT_DIR / ".DS_Store")

        intake = take_in_recordings(gallery)

        assert intake.success
        assert len(discover_gps_tracks(gallery)) == 2
        assert set(_links(ride)) == set(_links(hike)) == _track_ids(gallery)
        assert [_links(album) for album in others] == [(), (), ()]
        assert not (ride / GPS_IMPORT_DIR).exists()
        assert not (hike / GPS_IMPORT_DIR).exists()

    def test_album_without_a_series_gets_its_own_only(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - 01 - Lake")
        other, _ = make_gallery_album(gallery, "2024-07-14 - 02 - Town")
        write_recording(album / GPS_IMPORT_DIR / "lake.gpx")

        take_in_recordings(gallery)

        assert set(_links(album)) == _track_ids(gallery)
        assert _links(other) == ()

    def test_known_recording_adds_only_what_is_missing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        linked, _ = make_gallery_album(gallery, "2024-07-14 - 01 - Lake trip - Ride")
        other, _ = make_gallery_album(gallery, "2024-07-14 - 02 - Lake trip - Hike")
        _, track = make_gps_track(gallery)
        link = format_gps_recording_external_id(next(iter(track.recordings)))
        before = f"# Mine\nrecorded:\n- gps-track: {link}\n"
        write_file(activities_path(linked), before)
        write_recording(linked / GPS_IMPORT_DIR / "again.gpx")

        intake = take_in_recordings(gallery)

        assert [done.is_known for done in intake.imports] == [True]
        assert len(discover_gps_tracks(gallery)) == 1
        assert activities_path(linked).read_text() == before
        assert _links(other) == (format_gps_track_external_id(track.id),)
        assert not (linked / GPS_IMPORT_DIR).exists()

    def test_leaves_what_is_no_recording(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Lake")
        write_recording(album / GPS_IMPORT_DIR / "lake.gpx")
        write_file(album / GPS_IMPORT_DIR / "notes.txt")

        intake = take_in_recordings(gallery)

        assert [error.path.name for error in intake.refused] == ["notes.txt"]
        assert set(_links(album)) == _track_ids(gallery)
        staging = album / GPS_IMPORT_DIR
        assert [path.name for path in staging.iterdir()] == ["notes.txt"]

    def test_takes_nothing_in_when_an_album_cannot_be_linked(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - 01 - Lake trip - Ride")
        other, _ = make_gallery_album(gallery, "2024-07-14 - 02 - Lake trip - Hike")
        write_file(activities_path(other), "recorded: [{gps-track: gps-track_x}]\n")
        write_recording(album / GPS_IMPORT_DIR / "lake.gpx")
        before = tree_snapshot(gallery)

        intake = take_in_recordings(gallery)

        assert [type(error) for error in intake.obstacles] == [CuratedLayoutError]
        assert tree_snapshot(gallery) == before

    def test_event_of_the_series_gets_the_activity_once(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        hike, first = make_gallery_album(gallery, "2024-07-14 - Lake trip - Hike")
        _, second = make_gallery_album(gallery, "2024-07-15 - Lake trip - Rest")
        event, _ = make_event(
            gallery,
            "2024-07-14--2024-07-15 - Lake trip",
            albums=[first, second],
        )
        metadata = load_collection_metadata(event)
        assert metadata is not None
        save_collection_metadata(
            event,
            metadata.model_copy(update={"activities": ["camping"]}),
        )
        write_recording(hike / GPS_IMPORT_DIR / "lake.gpx")

        intake = take_in_recordings(gallery)

        assert intake.event_activities == {event: ("hiking",)}
        metadata = load_collection_metadata(event)
        assert metadata is not None
        assert metadata.activities == ["camping", "hiking"]

        # The user removes it: the same recording again adds no link.
        save_collection_metadata(event, metadata.model_copy(update={"activities": []}))
        write_recording(hike / GPS_IMPORT_DIR / "lake.gpx")
        assert take_in_recordings(gallery).event_activities == {}

    @pytest.mark.parametrize(
        ("album", "title"),
        [("Lake", "Lake"), ("Lake trip - Hike", "Weekend")],
        ids=["no-series", "other-event"],
    )
    def test_other_events_get_no_activity(
        self,
        tmp_path: Path,
        album: str,
        title: str,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album_dir, album_id = make_gallery_album(gallery, f"2024-07-14 - {album}")
        make_event(gallery, f"2024-07-14 - {title}", albums=[album_id])
        write_recording(album_dir / GPS_IMPORT_DIR / "lake.gpx")

        assert take_in_recordings(gallery).event_activities == {}

    def test_walk_is_not_written_on_the_event(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, album_id = make_gallery_album(gallery, "2024-07-14 - Lisbon - Dinner")
        make_event(gallery, "2024-07-14 - Lisbon", albums=[album_id])
        track_dir, track = make_gps_track(gallery)
        save_gps_track_metadata(
            track_dir,
            track.model_copy(update={"activities": ("walk",)}),
        )
        write_recording(album / GPS_IMPORT_DIR / "dinner.gpx")

        intake = take_in_recordings(gallery)

        assert list(intake.links) == [album]
        assert intake.event_activities == {}

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Lake")
        write_recording(album / GPS_IMPORT_DIR / "lake.gpx")
        before = tree_snapshot(gallery)

        intake = take_in_recordings(gallery, dry_run=True)

        assert list(intake.links) == [album]
        assert tree_snapshot(gallery) == before
