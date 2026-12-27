import shutil
from pathlib import Path

from photree.gps_track.check import (
    GpsTrackIssueKind,
    check_gps_track,
    check_gps_tracks,
)
from photree.gps_track.recordings import refresh_gps_track
from photree.gps_track.store.discovery import discover_gps_tracks, find_unfiled_files
from photree.gps_track.store.metadata import gps_track_metadata_path
from tests.testkit import make_gps_track, write_file


def _kinds(track: Path) -> list[GpsTrackIssueKind]:
    return [i.kind for i in check_gps_track(track).issues]


class TestCheckGpsTrack:
    def test_complete_track_passes(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path)

        assert check_gps_track(track).success

    def test_reports_the_files_that_do_not_match(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path)
        (track / "lake.gpx").rename(track / "hill.gpx")

        assert _kinds(track) == [
            GpsTrackIssueKind.MISSING_FILE,
            GpsTrackIssueKind.UNREGISTERED_FILE,
        ]

    def test_reports_a_file_it_cannot_read(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path, files=[])
        write_file(track / "notes.txt")
        refresh_gps_track(track)

        assert [(i.kind, i.text) for i in check_gps_track(track).issues] == [
            (GpsTrackIssueKind.UNREADABLE_FILE, "notes.txt"),
        ]

    def test_reports_files_in_a_directory_of_the_track(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path)
        write_file(track / "phone/a.gpx")
        write_file(track / "phone/sub/deep.gpx")
        write_file(track / "phone/.DS_Store")

        assert [(i.kind, i.text) for i in check_gps_track(track).issues] == [
            (GpsTrackIssueKind.MISPLACED_FILE, "phone/a.gpx"),
            (GpsTrackIssueKind.MISPLACED_FILE, "phone/sub/deep.gpx"),
        ]

    def test_reports_a_track_without_recording(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path, files=[])

        assert _kinds(track) == [GpsTrackIssueKind.NO_RECORDING]

    def test_reports_missing_and_unusable_metadata(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path)
        gps_track_metadata_path(track).write_text("", encoding="utf-8")
        unusable = _kinds(track)
        gps_track_metadata_path(track).unlink()

        assert unusable == [GpsTrackIssueKind.INVALID_METADATA]
        assert _kinds(track) == [GpsTrackIssueKind.NO_METADATA]


class TestCheckGpsTracks:
    def test_copied_track_shares_its_ids(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path)
        copy = track.with_name(f"{track.name} - 02")
        shutil.copytree(track, copy)

        results = check_gps_tracks([track, copy])

        assert [
            [(i.kind, i.others) for i in r.issues if i.text.startswith("gps-track_")]
            for r in results
        ] == [
            [(GpsTrackIssueKind.DUPLICATE_ID, (copy,))],
            [(GpsTrackIssueKind.DUPLICATE_ID, (track,))],
        ]


class TestDiscovery:
    def test_finds_tracks_without_metadata_and_loose_files(
        self,
        tmp_path: Path,
    ) -> None:
        track, _ = make_gps_track(tmp_path)
        by_hand = tmp_path / "gps-tracks/2024/20240714T133000Z"
        write_file(by_hand / "strava.fit")
        loose = tmp_path / "gps-tracks/2024/hike.gpx"
        write_file(loose)

        assert set(discover_gps_tracks(tmp_path)) == {track, by_hand}
        assert find_unfiled_files(tmp_path) == (loose,)
