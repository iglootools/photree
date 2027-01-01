"""What both image engines do alike, and which one a system gets."""

import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from PIL import Image, ImageCms, ImageOps

from photree.imageengine.engine import ImageEngine, ImageEngineError, ImageSize
from photree.imageengine.engines import local_image_engine
from photree.imageengine.pillow import PillowEngine
from photree.imageengine.sips import SipsEngine
from tests.dng_files import DNG_SIZE, write_dng

_CAPTURED = "2024:07:14 10:00:00"
_ORIENTATION, _MAKE, _EXIF_IFD, _DATE_TIME_ORIGINAL = 274, 271, 34665, 36867

_LANDSCAPE = (320, 200)
_RED, _BLUE = (200, 40, 40), (40, 40, 200)

ENGINES = [
    pytest.param(PillowEngine(), id="pillow"),
    # By system and not by whether it is installed: a Mac without sips fails.
    pytest.param(
        SipsEngine(),
        id="sips",
        marks=pytest.mark.skipif(
            sys.platform != "darwin",
            reason="sips is part of macOS",
        ),
    ),
]


def _profile() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _write_photo(path: Path, *, orientation: int = 1) -> None:
    """Write a landscape image with its left half red, its right half blue."""
    PillowEngine().convert_to_heic(_jpeg(path, orientation=orientation), path)


def _jpeg(path: Path, *, orientation: int) -> Path:
    image = Image.new("RGB", _LANDSCAPE, _BLUE)
    image.paste(_RED, (0, 0, _LANDSCAPE[0] // 2, _LANDSCAPE[1]))
    exif = Image.Exif()
    exif[_MAKE] = "photree"
    exif[_ORIENTATION] = orientation
    exif.get_ifd(_EXIF_IFD)[_DATE_TIME_ORIGINAL] = _CAPTURED
    jpeg = path.with_suffix(".source.jpg")
    image.save(jpeg, exif=exif, icc_profile=_profile(), quality=95)
    return jpeg


def _write_heic(path: Path) -> None:
    _write_photo(path)


def _write_preview_dng(path: Path) -> None:
    write_dng(path, preview_size=DNG_SIZE)


def _upright(path: Path) -> Image.Image:
    """Return the image as a viewer shows it, whether by its pixels or its tag."""
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert("RGB")


def _is_close(
    found: float | tuple[int, ...] | None,
    expected: tuple[int, int, int],
) -> bool:
    assert isinstance(found, tuple)
    return all(abs(a - b) < 30 for a, b in zip(found, expected, strict=True))


@pytest.mark.parametrize("engine", ENGINES)
class TestConvertToJpeg:
    @pytest.mark.parametrize(
        ("name", "write", "size"),
        [
            ("IMG_0001.HEIC", _write_heic, _LANDSCAPE),
            ("IMG_0001.DNG", _write_preview_dng, DNG_SIZE),
        ],
        ids=["heic", "dng"],
    )
    def test_keeps_size_and_metadata(
        self,
        tmp_path: Path,
        engine: ImageEngine,
        name: str,
        write: Callable[[Path], None],
        size: tuple[int, int],
    ) -> None:
        src, dst = tmp_path / name, tmp_path / "out.jpg"
        write(src)

        engine.convert_to_jpeg(src, dst)

        with Image.open(dst) as jpeg:
            assert jpeg.format == "JPEG"
            assert jpeg.size == size
            assert jpeg.getexif()[_MAKE] == "photree"
            assert jpeg.getexif().get_ifd(_EXIF_IFD)[_DATE_TIME_ORIGINAL] == _CAPTURED

    def test_keeps_colors_and_their_profile(
        self,
        tmp_path: Path,
        engine: ImageEngine,
    ) -> None:
        src, dst = tmp_path / "IMG_0001.HEIC", tmp_path / "out.jpg"
        _write_photo(src)

        engine.convert_to_jpeg(src, dst)

        shown = _upright(dst)
        assert _is_close(shown.getpixel((40, 100)), _RED)
        assert _is_close(shown.getpixel((280, 100)), _BLUE)
        with Image.open(dst) as jpeg:
            assert jpeg.info.get("icc_profile")

    def test_heic_without_metadata_converts(
        self,
        tmp_path: Path,
        engine: ImageEngine,
    ) -> None:
        bare, src, dst = (tmp_path / n for n in ("bare.jpg", "IMG_0001.HEIC", "o.jpg"))
        Image.new("RGB", _LANDSCAPE, _RED).save(bare)
        PillowEngine().convert_to_heic(bare, src)

        engine.convert_to_jpeg(src, dst)

        with Image.open(dst) as jpeg:
            assert jpeg.size == _LANDSCAPE

    def test_rotated_dng_is_shown_upright(
        self,
        tmp_path: Path,
        engine: ImageEngine,
    ) -> None:
        src, dst = tmp_path / "IMG_0001.DNG", tmp_path / "out.jpg"
        write_dng(src, preview_size=DNG_SIZE, orientation=6)

        engine.convert_to_jpeg(src, dst)

        assert _upright(dst).size == (DNG_SIZE[1], DNG_SIZE[0])

    def test_jpeg_named_as_a_raw_image_converts(
        self,
        tmp_path: Path,
        engine: ImageEngine,
    ) -> None:
        src, dst = tmp_path / "IMG_0001.DNG", tmp_path / "out.jpg"
        _jpeg(tmp_path / "IMG_0001.HEIC", orientation=1).rename(src)

        engine.convert_to_jpeg(src, dst)

        assert _upright(dst).size == _LANDSCAPE

    @pytest.mark.parametrize("name", ["IMG_0001.HEIC", "IMG_0001.DNG"])
    def test_damaged_image_is_an_error(
        self,
        tmp_path: Path,
        engine: ImageEngine,
        name: str,
    ) -> None:
        src = tmp_path / name
        src.write_bytes(b"II*\0 not an image" * 10)

        with pytest.raises(ImageEngineError, match=name) as error:
            engine.convert_to_jpeg(src, tmp_path / "out.jpg")

        assert error.value.path == src
        assert not (tmp_path / "out.jpg").exists()


@pytest.mark.parametrize("engine", ENGINES)
class TestWriteThumbnail:
    @pytest.mark.parametrize(
        ("max_dimension", "expected"),
        [(160, (160, 100)), (1600, _LANDSCAPE)],
        ids=["shrinks", "never-enlarges"],
    )
    def test_size(
        self,
        tmp_path: Path,
        engine: ImageEngine,
        max_dimension: int,
        expected: tuple[int, int],
    ) -> None:
        src, dst = tmp_path / "IMG_0001.HEIC", tmp_path / "out.jpg"
        _write_photo(src)

        size = engine.write_thumbnail(src, dst, max_dimension=max_dimension)

        assert size == ImageSize(*_LANDSCAPE)
        assert _upright(dst).size == expected

    def test_rotated_jpeg_is_shown_upright(
        self,
        tmp_path: Path,
        engine: ImageEngine,
    ) -> None:
        src, dst = _jpeg(tmp_path / "x.heic", orientation=6), tmp_path / "out.jpg"

        engine.write_thumbnail(src, dst, max_dimension=160)

        assert _upright(dst).size == (100, 160)


@pytest.mark.parametrize("engine", ENGINES)
def test_identity_names_the_engine(engine: ImageEngine) -> None:
    assert engine.identity.startswith(("pillow ", "sips"))


@pytest.mark.parametrize(
    ("platform", "expected"),
    [("darwin", SipsEngine()), ("linux", PillowEngine())],
)
def test_engine_follows_the_system(platform: str, expected: ImageEngine) -> None:
    assert local_image_engine(platform) == expected
