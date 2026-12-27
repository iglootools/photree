"""Build GPS recordings, in the formats photree reads."""

import struct
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

_FIT_EPOCH = datetime(1989, 12, 31, tzinfo=UTC)
_ENUM, _UINT16, _SINT32, _UINT32 = 0x00, 0x84, 0x85, 0x86
_FORMATS = {_ENUM: "B", _UINT16: "H", _SINT32: "i", _UINT32: "I"}
_GARMIN = 1
HIKING = 17
CYCLING = 2
WALKING = 11

CALGARY = (51.05, -114.07)

type _Field = tuple[int, int, int]
"""The number of a FIT field, its base type, and its value."""


def _crc(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _message(number: int, fields: Sequence[_Field]) -> bytes:
    """Return a definition message and the data message it defines."""
    sizes = [struct.calcsize(_FORMATS[base]) for _, base, _ in fields]
    definition = struct.pack("<BBBHB", 0x40, 0, 0, number, len(fields)) + b"".join(
        struct.pack("BBB", field, size, base)
        for (field, base, _), size in zip(fields, sizes, strict=True)
    )
    layout = "<B" + "".join(_FORMATS[base] for _, base, _ in fields)
    return definition + struct.pack(layout, 0, *(value for _, _, value in fields))


def _seconds(time: datetime) -> int:
    return int((time - _FIT_EPOCH).total_seconds())


def write_fit(
    path: Path,
    start: datetime,
    *,
    sports: Sequence[int] = (HIKING,),
    has_offset: bool = True,
) -> Path:
    """
    Write a FIT activity with an hour of each of *sports*, 5 km and 300 m up each.

    It starts in Calgary. The UTC offset of *start* is the watch's, which the
    file leaves out without *has_offset*.
    """
    lat, lon = (round(degrees * 2**31 / 180) for degrees in CALGARY)
    sessions = [
        _message(
            18,
            [
                (253, _UINT32, _seconds(start)),
                (2, _UINT32, _seconds(start + timedelta(hours=i))),
                (3, _SINT32, lat),
                (4, _SINT32, lon),
                (5, _ENUM, sport),
                (7, _UINT32, 3_600_000),
                (9, _UINT32, 500_000),
                (22, _UINT16, 300),
            ],
        )
        for i, sport in enumerate(sports)
    ]
    offset = start.utcoffset() or timedelta(0)
    local = _seconds(start) + int(offset.total_seconds())
    activity: list[_Field] = [
        (253, _UINT32, _seconds(start)),
        *([(5, _UINT32, local)] if has_offset else []),
    ]
    data = b"".join(
        [
            _message(0, [(0, _ENUM, 4), (1, _UINT16, _GARMIN), (2, _UINT16, 3889)]),
            *sessions,
            _message(34, activity),
        ],
    )
    header = struct.pack("<BBHI4s", 14, 0x20, 2132, len(data), b".FIT")
    whole = header + struct.pack("<H", _crc(header)) + data
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(whole + struct.pack("<H", _crc(whole)))
    return path


def write_gpx(
    path: Path,
    start: datetime | None,
    *,
    activity: str = "Hiking",
    creator: str = "Trail 100",
) -> Path:
    """
    Write a GPX track of three points in Calgary, ten minutes apart, going north.

    With no *start*, its points have no time, as those of a planned route.
    """
    lat, lon = CALGARY
    points = "".join(
        f'<trkpt lat="{lat + i / 100}" lon="{lon}"><ele>{1000 + 50 * i}</ele>'
        + (
            f"<time>{(start + timedelta(minutes=10 * i)).astimezone(UTC):%FT%TZ}</time>"
            if start is not None
            else ""
        )
        + "</trkpt>"
        for i in range(3)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'<gpx xmlns="http://www.topografix.com/GPX/1/1" creator="{creator}"><trk>'
        f"<type>{activity}</type><trkseg>{points}</trkseg></trk></gpx>",
        encoding="utf-8",
    )
    return path
