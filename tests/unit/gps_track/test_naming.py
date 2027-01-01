from datetime import datetime, timedelta, timezone

import pytest

from photree.foundation.naming import NamingIssueCode
from photree.gps_track.id import generate_gps_recording_id, generate_gps_track_id
from photree.gps_track.naming import (
    check_gps_track_naming,
    choose_free_name,
    compute_gps_track_name,
    is_named,
)
from photree.gps_track.store.protocol import GpsRecording, GpsTrackMetadata

_START = datetime(2024, 7, 14, 7, 30, 5, tzinfo=timezone(timedelta(hours=-6)))
_NAME = "20240714T133005Z - hiking - 6h05 - 12.4km - 980m"


def _metadata(
    *recordings: GpsRecording,
    activities: tuple[str, ...] | None = None,
) -> GpsTrackMetadata:
    return GpsTrackMetadata(
        id=generate_gps_track_id(),
        activities=activities,
        recordings={generate_gps_recording_id(): recording for recording in recordings},
    )


def _hike(start: datetime = _START) -> GpsRecording:
    return GpsRecording(
        file="a.fit",
        start=start,
        end=start + timedelta(hours=6, minutes=5, seconds=59),
        activities=("hiking",),
        distance_km=12.4,
        climb_m=980,
    )


class TestComputeGpsTrackName:
    def test_says_when_what_how_far_and_how_high(self) -> None:
        name = compute_gps_track_name(_metadata(_hike()))

        assert name == _NAME
        assert check_gps_track_naming(name) == ()

    def test_leaves_out_what_the_recording_does_not_say(self) -> None:
        metadata = _metadata(GpsRecording(file="a.gpx", start=_START))

        assert compute_gps_track_name(metadata) == "20240714T133005Z"
        assert compute_gps_track_name(_metadata(GpsRecording(file="a.txt"))) is None

    def test_gives_the_hours_of_a_short_outing_too(self) -> None:
        end = _START + timedelta(minutes=25)
        metadata = _metadata(GpsRecording(file="a.kml", start=_START, end=end))

        assert compute_gps_track_name(metadata) == "20240714T133005Z - 0h25"

    def test_follows_the_first_recording_and_the_users_activities(self) -> None:
        later = _hike(_START + timedelta(minutes=5))

        name = compute_gps_track_name(
            _metadata(later, _hike(), activities=("cycling", "via/ferrata: easy.")),
        )

        assert (
            name
            == "20240714T133005Z - cycling+via-ferrata- easy - 6h05 - 12.4km - 980m"
        )
        assert check_gps_track_naming(name) == ()


class TestCheckGpsTrackNaming:
    @pytest.mark.parametrize(
        "name",
        ["2024-07-14 - Lake", "20240714T073005-0600", "20240230T073005Z", "Lake"],
    )
    def test_needs_a_start(self, name: str) -> None:
        assert [i.code for i in check_gps_track_naming(name)] == [
            NamingIssueCode.UNPARSEABLE,
        ]

    def test_reports_what_other_disks_cannot_store(self) -> None:
        issues = check_gps_track_naming("20240714T073005Z - Lake: day 1")

        assert [i.code for i in issues] == [NamingIssueCode.UNPORTABLE_CHARACTER]


class TestChooseFreeName:
    def test_numbers_the_tracks_of_one_name(self) -> None:
        second = choose_free_name(_NAME, {_NAME})

        assert choose_free_name(_NAME, set()) == _NAME
        assert second == f"{_NAME} - 02"
        assert choose_free_name(_NAME, {_NAME, second}) == f"{_NAME} - 03"
        assert is_named(second, _NAME)
        assert not is_named(f"{_NAME} - Lake", _NAME)
