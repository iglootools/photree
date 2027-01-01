"""Small DNG files, written byte by byte: no library that writes them is installed."""

import io
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

from PIL import Image

DNG_SIZE = (192, 128)
"""The ``(width, height)`` of the raw image, more than LibRaw's minimum."""

_BLACK, _WHITE = 0, 65535


class Compression(IntEnum):
    """How a DNG stores its raw data, as in its ``Compression`` tag."""

    NONE = 1
    JPEG_XL = 52546


class _Type(IntEnum):
    BYTE = 1
    ASCII = 2
    SHORT = 3
    LONG = 4
    RATIONAL = 5
    SRATIONAL = 10


_FORMATS = {
    _Type.BYTE: "B",
    _Type.ASCII: "B",
    _Type.SHORT: "H",
    _Type.LONG: "I",
    _Type.RATIONAL: "II",
    _Type.SRATIONAL: "ii",
}


@dataclass(frozen=True)
class _Tag:
    tag: int
    type: _Type
    values: Sequence[int]

    @property
    def count(self) -> int:
        return len(self.values) // len(_FORMATS[self.type])

    @property
    def data(self) -> bytes:
        code = _FORMATS[self.type][0]
        return struct.pack(f"<{len(self.values)}{code}", *self.values)


def _text(tag: int, text: str) -> _Tag:
    return _Tag(tag, _Type.ASCII, text.encode() + b"\0")


def _ifd(tags: Sequence[_Tag], offset: int) -> bytes:
    """Return the directory of *tags*, to put at *offset*, with its data after it."""
    data_offset = offset + 2 + 12 * len(tags) + 4
    entries, data = b"", b""
    for tag in sorted(tags, key=lambda t: t.tag):
        entries += struct.pack("<HHI", tag.tag, tag.type, tag.count)
        if len(tag.data) <= 4:
            entries += tag.data.ljust(4, b"\0")
        else:
            entries += struct.pack("<I", data_offset + len(data))
            data += tag.data.ljust(len(tag.data) + len(tag.data) % 2, b"\0")
    return struct.pack("<H", len(tags)) + entries + bytes(4) + data


def write_dng(
    path: Path,
    *,
    color: tuple[int, int, int] = (200, 60, 60),
    preview_size: tuple[int, int] | None = None,
    preview_color: tuple[int, int, int] = (60, 60, 200),
    orientation: int = 1,
    compression: Compression = Compression.NONE,
) -> None:
    """
    Write a DNG of one *color*, taken on 2024-07-14 at 10:00.

    With *preview_size*, it embeds a JPEG of *preview_color*, another one so that a
    test can tell which of the two was used. With :attr:`Compression.JPEG_XL`, the
    raw data is not valid, which no reader here gets far enough to notice.
    """
    width, height = DNG_SIZE
    red, green, blue = (round(c / 255 * _WHITE) for c in color)
    rows = (
        struct.pack("<HH", red, green) * (width // 2),
        struct.pack("<HH", green, blue) * (width // 2),
    )
    raw = b"".join(rows) * (height // 2)
    preview = _jpeg(preview_size, preview_color) if preview_size is not None else b""

    raw_offset = 8
    preview_offset = raw_offset + len(raw)
    exif_offset = preview_offset + len(preview) + len(preview) % 2
    exif = _ifd([_text(36867, "2024:07:14 10:00:00")], exif_offset)
    raw_ifd_offset = exif_offset + len(exif)
    raw_ifd = _ifd(
        [
            _Tag(254, _Type.LONG, [0]),  # NewSubfileType: the main image
            _Tag(256, _Type.LONG, [width]),
            _Tag(257, _Type.LONG, [height]),
            _Tag(258, _Type.SHORT, [16]),  # BitsPerSample
            _Tag(259, _Type.SHORT, [compression]),
            _Tag(262, _Type.SHORT, [32803]),  # PhotometricInterpretation: CFA
            _Tag(273, _Type.LONG, [raw_offset]),  # StripOffsets
            _Tag(277, _Type.SHORT, [1]),  # SamplesPerPixel
            _Tag(278, _Type.LONG, [height]),  # RowsPerStrip
            _Tag(279, _Type.LONG, [len(raw)]),  # StripByteCounts
            _Tag(33421, _Type.SHORT, [2, 2]),  # CFARepeatPatternDim
            _Tag(33422, _Type.BYTE, [0, 1, 1, 2]),  # CFAPattern: RGGB
            _Tag(50714, _Type.SHORT, [_BLACK]),
            _Tag(50717, _Type.LONG, [_WHITE]),
        ],
        raw_ifd_offset,
    )
    main_offset = raw_ifd_offset + len(raw_ifd)
    main = [
        _text(271, "photree"),  # Make
        _text(272, "Test Camera"),  # Model
        _Tag(274, _Type.SHORT, [orientation]),
        _Tag(330, _Type.LONG, [raw_ifd_offset]),  # SubIFDs
        _Tag(34665, _Type.LONG, [exif_offset]),
        _Tag(50706, _Type.BYTE, [1, 4, 0, 0]),  # DNGVersion
        _text(50708, "photree Test Camera"),  # UniqueCameraModel
        # ColorMatrix1, from XYZ to the camera: those of sRGB, under D65
        _Tag(
            50721,
            _Type.SRATIONAL,
            [
                v
                for n in (32406, -15372, -4986, -9689, 18758, 415, 557, -2040, 10570)
                for v in (n, 10000)
            ],
        ),
        _Tag(50728, _Type.RATIONAL, [1, 1] * 3),  # AsShotNeutral
        _Tag(50778, _Type.SHORT, [21]),  # CalibrationIlluminant1: D65
        *(
            [
                _Tag(254, _Type.LONG, [1]),  # NewSubfileType: a preview
                _Tag(256, _Type.LONG, [preview_size[0]]),
                _Tag(257, _Type.LONG, [preview_size[1]]),
                _Tag(258, _Type.SHORT, [8, 8, 8]),
                _Tag(259, _Type.SHORT, [7]),  # Compression: JPEG
                _Tag(262, _Type.SHORT, [6]),  # PhotometricInterpretation: YCbCr
                _Tag(273, _Type.LONG, [preview_offset]),
                _Tag(277, _Type.SHORT, [3]),
                _Tag(278, _Type.LONG, [preview_size[1]]),
                _Tag(279, _Type.LONG, [len(preview)]),
            ]
            if preview_size is not None
            else []
        ),
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"II*\0"
        + struct.pack("<I", main_offset)
        + raw
        + preview.ljust(len(preview) + len(preview) % 2, b"\0")
        + exif
        + raw_ifd
        + _ifd(main, main_offset),
    )


def _jpeg(size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG")
    return buffer.getvalue()
