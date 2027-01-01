"""Which of the images a DNG holds the ``pillow`` engine uses, and when it has none."""

from pathlib import Path

import pytest
from PIL import Image

from photree.imageengine.engine import ImageSize, UnsupportedImageError
from photree.imageengine.pillow import PillowEngine
from tests.dng_files import DNG_SIZE, Compression, write_dng

_RAW, _PREVIEW = (200, 60, 60), (60, 60, 200)


def _is_preview(path: Path) -> bool:
    """Return whether the JPEG at *path* is blue, as the preview, and not red."""
    with Image.open(path) as image:
        pixel = image.convert("RGB").getpixel((20, 20))
    assert isinstance(pixel, tuple)
    return pixel[2] > pixel[0]


@pytest.mark.parametrize(
    ("preview_size", "from_preview"),
    [(DNG_SIZE, True), ((188, 126), True), ((96, 64), False), (None, False)],
    ids=["full-size", "cropped-border", "small", "none"],
)
def test_jpeg_comes_from_a_preview_only_at_full_size(
    tmp_path: Path,
    preview_size: tuple[int, int] | None,
    *,
    from_preview: bool,
) -> None:
    src, dst = tmp_path / "IMG_0001.DNG", tmp_path / "out.jpg"
    write_dng(src, color=_RAW, preview_size=preview_size, preview_color=_PREVIEW)

    PillowEngine().convert_to_jpeg(src, dst)

    assert _is_preview(dst) == from_preview


def test_thumbnail_comes_from_a_preview_large_enough_for_it(tmp_path: Path) -> None:
    src, dst = tmp_path / "IMG_0001.DNG", tmp_path / "out.jpg"
    write_dng(src, color=_RAW, preview_size=(96, 64), preview_color=_PREVIEW)

    size = PillowEngine().write_thumbnail(src, dst, max_dimension=90)

    assert size == ImageSize(*DNG_SIZE)
    assert _is_preview(dst)


def test_rendered_dng_is_upright(tmp_path: Path) -> None:
    src, dst = tmp_path / "IMG_0001.DNG", tmp_path / "out.jpg"
    write_dng(src, orientation=6)

    PillowEngine().convert_to_jpeg(src, dst)

    with Image.open(dst) as image:
        assert image.size == (DNG_SIZE[1], DNG_SIZE[0])
        assert image.getexif()[274] == 1


class TestJpegXl:
    """LibRaw opens a DNG compressed with JPEG XL, but cannot read its raw data."""

    def test_converts_from_a_full_size_preview(self, tmp_path: Path) -> None:
        src, dst = tmp_path / "IMG_0001.DNG", tmp_path / "out.jpg"
        write_dng(src, compression=Compression.JPEG_XL, preview_size=DNG_SIZE)

        PillowEngine().convert_to_jpeg(src, dst)

        assert _is_preview(dst)

    def test_is_unsupported_without_one(self, tmp_path: Path) -> None:
        src, dst = tmp_path / "IMG_0001.DNG", tmp_path / "out.jpg"
        write_dng(src, compression=Compression.JPEG_XL, preview_size=(96, 64))
        engine = PillowEngine()

        with pytest.raises(UnsupportedImageError) as error:
            engine.convert_to_jpeg(src, dst)

        assert error.value.engine == engine.identity
        assert not dst.exists()


def test_missing_file_is_not_an_unreadable_image(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        PillowEngine().convert_to_jpeg(tmp_path / "gone.HEIC", tmp_path / "out.jpg")
