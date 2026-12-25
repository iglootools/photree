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
from tests.testkit import make_gps_track, write_file


class TestInit:
    def test_gives_each_file_an_id(self, tmp_path: Path) -> None:
        track, metadata = make_gps_track(
            tmp_path,
            "2024-07-14 - Lake",
            files=["oregon-550.gpx", "strava.fit"],
        )

        assert load_gps_track_metadata(track) == metadata
        assert [r.file for r in metadata.recordings.values()] == [
            "oregon-550.gpx",
            "strava.fit",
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
        write_file(track / "strava.fit")

        result = refresh_gps_track(track)

        after = load_gps_track_metadata(track)
        assert after is not None
        assert (result.status, result.files) == (RefreshStatus.UPDATED, ("strava.fit",))
        assert after.id == before.id
        assert before.recordings.items() <= after.recordings.items()
        assert refresh_gps_track(track).status is RefreshStatus.UNCHANGED

    def test_source_goes_to_the_files_without_one(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path, "2024-07-14 - Lake", files=["a.gpx"])
        write_file(track / "b.gpx")

        first = refresh_gps_track(track, source="oregon-550")
        write_file(track / "c.fit")
        second = refresh_gps_track(track, source="strava")

        metadata = load_gps_track_metadata(track)
        assert metadata is not None
        assert (first.files, first.sourced) == (("b.gpx",), ("a.gpx",))
        assert (second.files, second.sourced) == (("c.fit",), ())
        assert {r.file: r.source for r in metadata.recordings.values()} == {
            "a.gpx": "oregon-550",
            "b.gpx": "oregon-550",
            "c.fit": "strava",
        }

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        track, before = make_gps_track(tmp_path, "2024-07-14 - Lake")
        write_file(track / "strava.fit")

        result = refresh_gps_track(track, dry_run=True)

        assert result.status is RefreshStatus.UPDATED
        assert load_gps_track_metadata(track) == before

    def test_renamed_file_gets_no_new_id(self, tmp_path: Path) -> None:
        track, before = make_gps_track(tmp_path, "2024-07-14 - Lake")
        rename_path(track / "oregon-550.gpx", track / "etrex.gpx")

        result = refresh_gps_track(track)

        assert result.status is RefreshStatus.MISSING_FILES
        assert result.files == ("oregon-550.gpx",)
        assert load_gps_track_metadata(track) == before

    def test_lost_metadata_is_not_made_up(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path, "2024-07-14 - Lake")
        gps_track_metadata_path(track).unlink()

        assert refresh_gps_track(track).status is RefreshStatus.NOT_INITIALIZED
        assert load_gps_track_metadata(track) is None
