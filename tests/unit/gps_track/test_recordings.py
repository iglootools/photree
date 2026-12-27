from pathlib import Path

import pytest

from photree.common.filechanges import rename_path
from photree.foundation.metadata_io import InvalidMetadataError, write_yaml
from photree.gps_track.recordings import (
    GpsTrackAlreadyInitializedError,
    RefreshStatus,
    init_gps_track,
    refresh_gps_track,
)
from photree.gps_track.store.metadata import (
    gps_track_metadata_path,
    load_gps_track_metadata,
)
from tests.testkit import make_gps_track, write_file, write_recording


class TestInit:
    def test_gives_each_file_an_id(self, tmp_path: Path) -> None:
        track, metadata = make_gps_track(
            tmp_path,
            "2024-07-14 - Lake",
            files=["lake.fit", "lake.gpx"],
        )

        assert load_gps_track_metadata(track) == metadata
        assert [r.file for r in metadata.recordings.values()] == [
            "lake.fit",
            "lake.gpx",
        ]
        assert len({metadata.id, *metadata.recordings}) == 3

    def test_never_replaces_the_ids(self, tmp_path: Path) -> None:
        track, metadata = make_gps_track(tmp_path, "2024-07-14 - Lake")

        with pytest.raises(GpsTrackAlreadyInitializedError) as exc_info:
            init_gps_track(track)

        assert exc_info.value.existing_id == metadata.id

    def test_an_id_that_is_no_uuid_is_refused(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path, "2024-07-14 - Lake")
        write_yaml(gps_track_metadata_path(track), {"id": "nope"})

        with pytest.raises(InvalidMetadataError):
            load_gps_track_metadata(track)


class TestRefresh:
    def test_adds_new_files_and_keeps_the_ids(self, tmp_path: Path) -> None:
        track, before = make_gps_track(tmp_path, "2024-07-14 - Lake")
        write_recording(track / "lake.fit", "2024-07-14")

        result = refresh_gps_track(track)

        after = load_gps_track_metadata(track)
        assert after is not None
        assert (result.status, result.files) == (
            RefreshStatus.UPDATED,
            ("lake.fit",),
        )
        assert after.id == before.id
        assert before.recordings.items() <= after.recordings.items()
        assert refresh_gps_track(track).status is RefreshStatus.UNCHANGED

    def test_reads_what_the_files_say(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path, "2024-07-14 - Lake", files=["lake.fit"])

        metadata = load_gps_track_metadata(track)

        assert metadata is not None
        [recording] = metadata.recordings.values()
        assert recording.start is not None
        assert recording.start.isoformat() == "2024-07-14T07:30:00-06:00"
        assert recording.activities == ("hiking",)
        assert (recording.distance_km, recording.climb_m) == (5.0, 300)
        assert recording.source == "instinct 2s"

    def test_reads_again_a_file_it_could_not_read(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path, "2024-07-14 - Lake", files=[])
        write_file(track / "lake.gpx", "cut short")
        refresh_gps_track(track)
        before = load_gps_track_metadata(track)
        assert refresh_gps_track(track).status is RefreshStatus.UNCHANGED
        write_recording(track / "lake.gpx", "2024-07-14")

        result = refresh_gps_track(track)

        after = load_gps_track_metadata(track)
        assert before is not None
        assert after is not None
        assert (result.status, result.read_files) == (
            RefreshStatus.UPDATED,
            ("lake.gpx",),
        )
        assert before.recordings.keys() == after.recordings.keys()
        assert [r.start is None for r in after.recordings.values()] == [False]

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        track, before = make_gps_track(tmp_path, "2024-07-14 - Lake")
        write_file(track / "lake.fit")

        result = refresh_gps_track(track, dry_run=True)

        assert result.status is RefreshStatus.UPDATED
        assert load_gps_track_metadata(track) == before

    def test_renamed_file_gets_no_new_id(self, tmp_path: Path) -> None:
        track, before = make_gps_track(tmp_path, "2024-07-14 - Lake")
        rename_path(track / "lake.gpx", track / "hill.gpx")

        result = refresh_gps_track(track)

        assert result.status is RefreshStatus.MISSING_FILES
        assert result.files == ("lake.gpx",)
        assert load_gps_track_metadata(track) == before

    def test_lost_metadata_is_not_made_up(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path, "2024-07-14 - Lake")
        gps_track_metadata_path(track).unlink()

        assert refresh_gps_track(track).status is RefreshStatus.NOT_INITIALIZED
        assert load_gps_track_metadata(track) is None
