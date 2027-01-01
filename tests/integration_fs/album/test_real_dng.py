"""
Raw photos from real cameras, converted by this system's image engine.

They are too large to keep in the repository, so the weekly runs download them.
The ones the other tests write have all that the engine reads, but are of its author's
making: these show what cameras do.
"""

import hashlib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import pytest
from PIL import Image, ImageOps

from photree.imageengine.engines import local_image_engine

pytestmark = pytest.mark.weekly

# Published under CC0.
_SAMPLES = (
    "https://github.com/tellodaniel/revelraw-sample-raw-files/releases/download/v1"
)


@dataclass(frozen=True)
class _Sample:
    name: str
    sha256: str
    model: str
    taken: str
    shown_size: tuple[int, int]


_IPHONE = _Sample(
    # Has a full-size preview, and is rotated.
    name="Apple-iPhone-12-Pro.DNG",
    sha256="e91e77a4533ed7cce551d83330676ea5c47dd5e55fb38adda7819366afdbdfc2",
    model="iPhone 12 Pro",
    taken="2020:12:29 14:24:45",
    shown_size=(3024, 4032),
)
_DRONE = _Sample(
    # Has a small preview only, so it is rendered from its raw data.
    name="DJI-Mavic-3-Pro.DNG",
    sha256="f33ddaf2a7fa70b395abced251faccea11100d2ab7e54ae0a6adbff043d72027",
    model="FC4382",
    taken="2025:05:06 18:47:49",
    shown_size=(4032, 3024),
)


def _download(sample: _Sample, directory: Path) -> Path:
    path = directory / sample.name
    url = f"{_SAMPLES}/{sample.name}"
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - the URL is a pinned https constant
        path.write_bytes(response.read())
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sample.sha256
    return path


@pytest.mark.parametrize("sample", [_IPHONE, _DRONE], ids=lambda s: s.name)
def test_converts_to_jpeg(tmp_path: Path, sample: _Sample) -> None:
    src, dst = _download(sample, tmp_path), tmp_path / "out.jpg"

    local_image_engine().convert_to_jpeg(src, dst)

    with Image.open(dst) as jpeg:
        exif = jpeg.getexif()
        assert exif[272] == sample.model
        assert exif.get_ifd(34665)[36867] == sample.taken
        assert exif.get_ifd(34853), "where it was taken is lost"
        size = ImageOps.exif_transpose(jpeg).size
    # sips crops the few pixels at the border that a camera marks as unused.
    assert all(
        abs(found - expected) <= 8
        for found, expected in zip(size, sample.shown_size, strict=True)
    )
