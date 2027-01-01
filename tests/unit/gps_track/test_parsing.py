import zipfile
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from textwrap import dedent

import pytest

from photree.gps_track.parsing import read_recording
from photree.gps_track.parsing.activity_types import parse_activity
from photree.gps_track.parsing.measures import compute_climb_m
from photree.gps_track.parsing.protocol import (
    RecordingError,
    RecordingErrorKind,
    TrackPoint,
)
from tests.gps_files import CYCLING, HIKING, WALKING, write_fit, write_gpx

_MDT = timezone(timedelta(hours=-6))
_START = datetime(2024, 7, 14, 7, 30, tzinfo=_MDT)


class TestFit:
    def test_reads_what_the_watch_measured(self, tmp_path: Path) -> None:
        facts = read_recording(write_fit(tmp_path / "a.fit", _START))

        assert (facts.start, facts.end) == (_START, _START + timedelta(hours=1))
        assert facts.activities == ("hiking",)
        assert facts.source == "instinct 2s"
        assert (facts.distance_km, facts.climb_m) == (5.0, 300)

    def test_a_multisport_outing_is_all_its_activities(self, tmp_path: Path) -> None:
        file = write_fit(tmp_path / "a.FIT", _START, sports=[CYCLING, HIKING, CYCLING])

        facts = read_recording(file)

        assert facts.activities == ("cycling", "hiking")
        assert facts.end == _START + timedelta(hours=3)
        assert facts.distance_km == 15.0

    def test_keeps_the_offset_the_watch_was_set_to(self, tmp_path: Path) -> None:
        start = _START.astimezone(timezone(timedelta(hours=5, minutes=30)))

        facts = read_recording(write_fit(tmp_path / "a.fit", start, sports=[WALKING]))

        assert facts.start.utcoffset() == timedelta(hours=5, minutes=30)
        assert facts.activities == ("walk",)

    def test_takes_the_offset_of_the_place_without_one(self, tmp_path: Path) -> None:
        file = write_fit(tmp_path / "a.fit", _START, has_offset=False)

        assert read_recording(file).start.utcoffset() == timedelta(hours=-6)


class TestGpx:
    def test_works_out_the_figures_and_the_local_time(self, tmp_path: Path) -> None:
        facts = read_recording(write_gpx(tmp_path / "a.gpx", _START))

        assert facts.start.isoformat() == "2024-07-14T07:30:00-06:00"
        assert facts.end - facts.start == timedelta(minutes=20)
        assert facts.activities == ("hiking",)
        assert facts.source == "Trail 100"
        assert (facts.distance_km, facts.climb_m) == (2.2, 100)

    def test_a_planned_route_is_no_recording(self, tmp_path: Path) -> None:
        with pytest.raises(RecordingError) as exc_info:
            read_recording(write_gpx(tmp_path / "a.gpx", None))

        assert exc_info.value.kind is RecordingErrorKind.NO_TIME


class TestTcx:
    def test_reads_the_sport_and_the_points(self, tmp_path: Path) -> None:
        points = "".join(
            f"<Trackpoint><Time>2024-07-14T13:{minute}:00.000Z</Time><Position>"
            f"<LatitudeDegrees>51.{minute}</LatitudeDegrees>"
            "<LongitudeDegrees>-114.07</LongitudeDegrees></Position></Trackpoint>"
            for minute in (30, 40)
        )
        file = tmp_path / "a.tcx"
        file.write_text(
            '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/'
            'TrainingCenterDatabase/v2"><Activities><Activity Sport="Biking">'
            f"<Lap><Track>{points}</Track></Lap><Creator><Name>Edge 530</Name>"
            "</Creator></Activity></Activities></TrainingCenterDatabase>",
            encoding="utf-8",
        )

        facts = read_recording(file)

        assert facts.start == _START
        assert (facts.activities, facts.source) == (("cycling",), "Edge 530")
        assert (facts.distance_km, facts.climb_m) == (11.1, None)


_KML = dedent("""\
    <?xml version="1.0" encoding="UTF-8"?>
    <kml xmlns="http://www.opengis.net/kml/2.2"
         xmlns:gx="http://www.google.com/kml/ext/2.2">
    <Document><Placemark><gx:Track>
      <when>2024-07-14T13:30:00Z</when>
      <when>2024-07-14T14:30:00Z</when>
      <gx:coord>-114.07 51.05 1000</gx:coord>
      <gx:coord>-114.07 51.15 1200</gx:coord>
    </gx:Track></Placemark></Document></kml>
""")


class TestKml:
    def test_reads_a_track_and_its_archive_alike(self, tmp_path: Path) -> None:
        kml, kmz = tmp_path / "a.kml", tmp_path / "a.kmz"
        kml.write_text(_KML, encoding="utf-8")
        with zipfile.ZipFile(kmz, "w") as archive:
            archive.writestr("doc.kml", _KML)

        facts = read_recording(kml)

        assert (facts.start, facts.end) == (_START, _START + timedelta(hours=1))
        assert (facts.distance_km, facts.climb_m) == (11.1, 200)
        assert read_recording(kmz) == facts

    def test_reads_marks_that_have_a_time(self, tmp_path: Path) -> None:
        file = tmp_path / "a.kml"
        file.write_text(
            "<kml><Placemark><TimeStamp><when>2024-07-14T13:30:00Z</when></TimeStamp>"
            "<Point><coordinates>-114.07,51.05,1000</coordinates></Point>"
            "</Placemark></kml>",
            encoding="utf-8",
        )

        assert read_recording(file).start == _START

    def test_a_plain_line_is_no_recording(self, tmp_path: Path) -> None:
        file = tmp_path / "a.kml"
        file.write_text(
            "<kml><Placemark><LineString><coordinates>-114,51,0 -114,52,0"
            "</coordinates></LineString></Placemark></kml>",
            encoding="utf-8",
        )

        with pytest.raises(RecordingError) as exc_info:
            read_recording(file)

        assert exc_info.value.kind is RecordingErrorKind.NO_TIME


class TestRefusals:
    @pytest.mark.parametrize(
        ("name", "content", "kind"),
        [
            ("a.txt", b"", RecordingErrorKind.UNKNOWN_FORMAT),
            ("a.fit", b"data", RecordingErrorKind.MALFORMED),
            ("a.gpx", b"data", RecordingErrorKind.MALFORMED),
            ("a.gpx", b"<html/>", RecordingErrorKind.MALFORMED),
            ("a.kmz", b"data", RecordingErrorKind.MALFORMED),
            (
                "a.gpx",
                b'<!DOCTYPE gpx [<!ENTITY a "a">]><gpx>&a;</gpx>',
                RecordingErrorKind.MALFORMED,
            ),
        ],
    )
    def test_says_what_is_wrong(
        self,
        name: str,
        content: bytes,
        kind: RecordingErrorKind,
        tmp_path: Path,
    ) -> None:
        (tmp_path / name).write_bytes(content)

        with pytest.raises(RecordingError) as exc_info:
            read_recording(tmp_path / name)

        assert exc_info.value.kind is kind


class TestParseActivity:
    @pytest.mark.parametrize(
        ("name", "activity"),
        [
            ("walking", "walk"),
            ("Biking", "cycling"),
            ("rock_climbing", "rock-climbing"),
            ("Other", None),
            ("9", None),
        ],
    )
    def test_uses_the_names_of_the_curated_activities(
        self,
        name: str,
        activity: str | None,
    ) -> None:
        assert parse_activity(name) == activity


class TestClimb:
    def test_leaves_out_what_a_receiver_makes_up(self) -> None:
        time = datetime(2024, 7, 14, tzinfo=UTC)
        points = [
            TrackPoint(time, elevation_m=e) for e in (100, 102, 99, 101, 150, 120, 140)
        ]

        assert compute_climb_m(points) == 70
