"""Read the formats written in XML: GPX, TCX and KML."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import IO
from xml.etree.ElementTree import (
    Element,
    ParseError,
)

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import parse

from photree.gps_track.parsing.activity_types import parse_activity
from photree.gps_track.parsing.measures import (
    compute_climb_m,
    compute_distance_km,
    to_local,
)
from photree.gps_track.parsing.protocol import Position, RecordingFacts, TrackPoint

XML_ERRORS = (ParseError, DefusedXmlException, ValueError, LookupError)
"""What reading a file that is damaged, or in none of the formats, raises."""


@dataclass(frozen=True)
class _Document:
    """What one of the formats says, before anything is worked out from it."""

    points: Iterable[TrackPoint]
    activity_names: Iterable[str | None] = ()
    source: str | None = None


def _local_name(element: Element) -> str:
    """Return the tag of *element* without its namespace: each version has its own."""
    return str(element.tag).rpartition("}")[2]


def _all(element: Element, name: str) -> Iterator[Element]:
    return (e for e in element.iter() if _local_name(e) == name)


def _text(element: Element, name: str) -> str | None:
    """Return the text of the first *name* inside *element*, ``None`` without any."""
    found = next(_all(element, name), None)
    text = (found.text or "").strip() if found is not None else ""
    return text if text != "" else None


def _parse_time(text: str) -> datetime:
    time = datetime.fromisoformat(text)
    # The formats ask for UTC, which some devices leave out.
    return time.astimezone(UTC) if time.tzinfo is not None else time.replace(tzinfo=UTC)


def _point(
    time: str | None,
    lat: str | None,
    lon: str | None,
    elevation: str | None,
) -> TrackPoint | None:
    return (
        TrackPoint(
            _parse_time(time),
            Position(float(lat), float(lon))
            if lat is not None and lon is not None
            else None,
            float(elevation) if elevation is not None else None,
        )
        if time is not None
        else None
    )


def _present(points: Iterable[TrackPoint | None]) -> Iterator[TrackPoint]:
    return (p for p in points if p is not None)


def _parse_gpx(root: Element) -> _Document:
    return _Document(
        _present(
            _point(_text(p, "time"), p.get("lat"), p.get("lon"), _text(p, "ele"))
            for p in _all(root, "trkpt")
        ),
        [
            child.text
            for track in _all(root, "trk")
            for child in track
            if _local_name(child) == "type"
        ],
        root.get("creator"),
    )


def _parse_tcx(root: Element) -> _Document:
    creator = next(_all(root, "Creator"), None)
    return _Document(
        _present(
            _point(
                _text(p, "Time"),
                _text(p, "LatitudeDegrees"),
                _text(p, "LongitudeDegrees"),
                _text(p, "AltitudeMeters"),
            )
            for p in _all(root, "Trackpoint")
        ),
        [activity.get("Sport") for activity in _all(root, "Activity")],
        _text(creator, "Name") if creator is not None else None,
    )


def _kml_point(
    time: str | None,
    coordinates: str | None,
    separator: str,
) -> TrackPoint | None:
    lon, lat, elevation, *_ = [
        *(coordinates or "").strip().split(separator),
        None,
        None,
        None,
    ]
    return _point(time, lat, lon, elevation)


def _parse_kml(root: Element) -> _Document:
    """
    Read the points of the tracks (``gx:Track``), and the marks that have a time.

    A plain line has no times, so it says nothing here.
    """
    tracks = (
        _kml_point(when.text, coord.text, " ")
        for track in _all(root, "Track")
        for when, coord in zip(_all(track, "when"), _all(track, "coord"), strict=True)
    )
    marks = (
        _kml_point(_text(stamp, "when"), _text(point, "coordinates"), ",")
        for mark in _all(root, "Placemark")
        for stamp in _all(mark, "TimeStamp")
        for point in _all(mark, "Point")
    )
    return _Document(_present((*tracks, *marks)))


_PARSERS: dict[str, Callable[[Element], _Document]] = {
    "gpx": _parse_gpx,
    "TrainingCenterDatabase": _parse_tcx,
    "kml": _parse_kml,
}


def read_xml(file: IO[bytes]) -> RecordingFacts | None:
    """
    Return what a GPX, TCX or KML file says, ``None`` when no point has a time.

    Raises one of :data:`XML_ERRORS` when it cannot be read.
    """
    root = parse(file).getroot()
    document = _PARSERS[_local_name(root)](root)
    points = sorted(document.points, key=lambda p: p.time)
    if not points:
        return None
    place = next((p.position for p in points if p.position is not None), None)
    start = to_local(points[0].time, place)
    activities = (
        parse_activity(name) for name in document.activity_names if name is not None
    )
    return RecordingFacts(
        start=start,
        end=points[-1].time.astimezone(start.tzinfo),
        activities=tuple(dict.fromkeys(a for a in activities if a is not None)),
        source=document.source,
        distance_km=compute_distance_km(points),
        climb_m=compute_climb_m(points),
    )
