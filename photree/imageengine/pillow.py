"""
The image engine of Linux and WSL2, which uses Python libraries.

Pillow reads HEIC through ``pillow-heif`` and ``rawpy`` reads DNG, so the engine
runs no external program. Each library is imported on first use: together they
take longer to load than the rest of a command, and macOS does not have them.

Images are turned upright: their pixels are rotated as their orientation tag says,
and the tag is reset, since ``pillow-heif`` and ``rawpy`` already do so themselves.
"""

import io
import warnings
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

from photree.common.fs import file_ext
from photree.common.sysdeps import SystemDependency
from photree.imageengine.engine import (
    ImageEngineError,
    ImageSize,
    UnsupportedImageError,
)

if TYPE_CHECKING:
    # Annotations only: both are imported on first use.
    import rawpy
    from PIL import Image

LIBRARIES = ("pillow", "pillow-heif", "rawpy")
"""The distributions the engine imports, as PyPI names them."""

_HEIF_EXTENSIONS = frozenset({".heic", ".heif"})
_DNG_EXTENSIONS = frozenset({".dng"})

_JPEG_QUALITY = 90

_FULL_SIZE_RATIO = 0.95
"""
How much of the raw image's longest side a preview needs to stand for it.

Cameras crop a few pixels at the border of the JPEG they embed.
"""

_KEPT_DNG_TAGS = (
    270,  # ImageDescription
    271,  # Make
    272,  # Model
    305,  # Software
    306,  # DateTime
    315,  # Artist
    33432,  # Copyright
)
"""
The main tags of a DNG that describe the photo, and so go to its JPEG.

The others describe how the DNG stores its pixels.
"""
_ORIENTATION_TAG = 274
_EXIF_IFD_TAG = 34665
_GPS_IFD_TAG = 34853


@dataclass(frozen=True)
class PillowEngine:
    """Converts images with Pillow, ``pillow-heif`` and ``rawpy``."""

    @property
    def identity(self) -> str:
        """Return the engine's name and the version of each of its libraries."""
        return _identity()

    @property
    def programs(self) -> tuple[SystemDependency, ...]:
        """Return no program: the engine is made of Python libraries."""
        return ()

    @property
    def formats(self) -> frozenset[str]:
        """Return the extensions of the formats the engine converts to JPEG."""
        return _HEIF_EXTENSIONS | _DNG_EXTENSIONS

    def convert_to_jpeg(self, src: Path, dst: Path) -> None:
        """Write *src* to *dst* as a JPEG, with its EXIF metadata."""
        image = _open(src)
        with _failures_about(src):
            image.convert("RGB").save(
                dst,
                format="JPEG",
                quality=_JPEG_QUALITY,
                # pillow-heif has it at None for an image without metadata.
                exif=image.info.get("exif") or b"",
                icc_profile=image.info.get("icc_profile"),
            )

    def write_thumbnail(
        self,
        src: Path,
        dst: Path,
        *,
        max_dimension: int,
    ) -> ImageSize:
        """Write *src* to *dst* as a small JPEG, and return the size of *src*."""
        from PIL import ImageOps  # noqa: PLC0415 - see the module's docstring

        size, image = _open_sized(src, needed=max_dimension)
        with _failures_about(src):
            image.thumbnail((max_dimension, max_dimension))
            upright = ImageOps.exif_transpose(image)
            upright.convert("RGB").save(
                dst,
                format="JPEG",
                quality=_JPEG_QUALITY,
                icc_profile=image.info.get("icc_profile"),
            )
        return size

    def convert_to_heic(self, src: Path, dst: Path) -> None:
        """Write *src* to *dst* as HEIC."""
        image = _open(src)
        with _failures_about(src):
            image.convert("RGB").save(dst, format="HEIF")


@cache
def _identity() -> str:
    return ", ".join(f"{name} {version(name)}" for name in LIBRARIES)


@cache
def _set_up_pillow() -> None:
    """Have Pillow read and write HEIC, and images of any size."""
    import pillow_heif  # noqa: PLC0415 - see the module's docstring
    from PIL import Image  # noqa: PLC0415 - see the module's docstring

    pillow_heif.register_heif_opener()
    # Of metadata it cannot read, for one: the user can do nothing about it, and it
    # would break the progress bar.
    warnings.filterwarnings("ignore", module=r"PIL\.")
    # Pillow refuses large images, to protect servers from those of strangers. These are
    # the user's own, and some panoramas are over its limit.
    Image.MAX_IMAGE_PIXELS = None  # noqa: DC05 -- Pillow reads it


@contextmanager
def _failures_about(src: Path) -> Generator[None]:
    """
    Raise what Pillow raises about *src* as :class:`ImageEngineError`.

    Depending on the format and on what is wrong with the file, Pillow raises any
    of these. Only those that are not an ``OSError`` are wrapped, along with those
    without an ``errno``: one that has it, such as a full disk, says enough.
    """
    from PIL import UnidentifiedImageError  # noqa: PLC0415 - see the module's docstring

    try:
        yield
    except UnidentifiedImageError as exc:
        # Its message has the whole path, and nothing else.
        raise ImageEngineError(path=src, detail="not an image") from exc
    except OSError as exc:
        if exc.errno is not None:
            raise
        raise ImageEngineError(path=src, detail=str(exc)) from exc
    except (ValueError, RuntimeError, SyntaxError, EOFError) as exc:
        raise ImageEngineError(path=src, detail=str(exc)) from exc


def _open(src: Path) -> Image.Image:
    """Return the image at *src* at its full size."""
    _, image = _open_sized(src, needed=None)
    return image


def _open_sized(src: Path, *, needed: int | None) -> tuple[ImageSize, Image.Image]:
    """
    Return the size of the image at *src*, and the image loaded.

    The image may be smaller than that size, but its longest side is not shorter
    than *needed*, or than the image's own. ``None`` asks for the full size.
    """
    from PIL import Image  # noqa: PLC0415 - see the module's docstring

    if file_ext(src.name) in _DNG_EXTENSIONS and _is_tiff(src):
        return _open_dng(src, needed=needed)
    else:
        _set_up_pillow()
        with _failures_about(src):
            image = Image.open(src)
            image.load()
            return ImageSize(*image.size), image


def _is_tiff(src: Path) -> bool:
    """
    Return whether the file at *src* is a TIFF, as every DNG is.

    One that is not may still be an image with the wrong extension, which Pillow,
    like ``sips``, tells from its content.
    """
    with src.open("rb") as file:
        return file.read(4) in {b"II*\0", b"MM\0*"}


def _open_dng(src: Path, *, needed: int | None) -> tuple[ImageSize, Image.Image]:
    """
    Return the JPEG preview of the DNG at *src* when it is large enough, else render it.

    The preview was made by the camera, so it has the colors the photographer saw,
    which a render from the raw data only comes close to. It can also be read when
    the raw data cannot, as in the ProRAW files compressed with JPEG XL.
    """
    import rawpy  # noqa: PLC0415 - see the module's docstring

    try:
        with rawpy.imread(str(src)) as raw:
            size = ImageSize(raw.sizes.width, raw.sizes.height)
            longest = max(size.width, size.height)
            image = _preview(
                raw,
                min_side=min(needed or longest, round(longest * _FULL_SIZE_RATIO)),
            ) or _render(raw, src)
    except rawpy.LibRawError as exc:
        raise ImageEngineError(path=src, detail=_libraw_message(exc)) from exc
    image.info["exif"] = _dng_exif(src)
    return size, image


def _preview(raw: rawpy.RawPy, *, min_side: int) -> Image.Image | None:
    """Return the upright preview *raw* embeds, unless smaller than *min_side*."""
    import rawpy  # noqa: PLC0415 - see the module's docstring
    from PIL import Image  # noqa: PLC0415 - see the module's docstring

    _set_up_pillow()
    try:
        thumb = raw.extract_thumb()
        if thumb.format is not rawpy.ThumbFormat.JPEG or not isinstance(
            thumb.data,
            bytes,
        ):
            return None
        preview = Image.open(io.BytesIO(thumb.data))
        if max(preview.size) < min_side:
            return None
        preview.load()
    # A preview that is missing or damaged is no reason to fail: the raw data is there.
    except rawpy.LibRawError, OSError, ValueError, SyntaxError:
        return None
    return _upright(preview, flip=raw.sizes.flip)


def _upright(preview: Image.Image, *, flip: int) -> Image.Image:
    """
    Rotate *preview* as *flip* says, LibRaw's reading of the DNG's orientation.

    The orientation tag of the preview itself, when it has one, is not always that
    of the DNG.
    """
    from PIL import Image  # noqa: PLC0415 - see the module's docstring

    rotation = {
        3: Image.Transpose.ROTATE_180,
        5: Image.Transpose.ROTATE_90,
        6: Image.Transpose.ROTATE_270,
    }.get(flip)
    if rotation is None:
        return preview
    else:
        rotated = preview.transpose(rotation)
        rotated.info = dict(preview.info)
        return rotated


def _render(raw: rawpy.RawPy, src: Path) -> Image.Image:
    """Return the image developed from the raw data, upright and in sRGB."""
    import rawpy  # noqa: PLC0415 - see the module's docstring
    from PIL import Image  # noqa: PLC0415 - see the module's docstring

    try:
        pixels = raw.postprocess(use_camera_wb=True)
    except (rawpy.LibRawFileUnsupportedError, rawpy.NotSupportedError) as exc:
        # LibRaw opened the file, so it is a DNG, but not one whose raw data this
        # release can read.
        raise UnsupportedImageError(
            path=src,
            detail="this DNG stores its raw data in a way LibRaw cannot read",
            engine=_identity(),
        ) from exc
    return Image.fromarray(pixels)


def _dng_exif(src: Path) -> bytes:
    """
    Return the EXIF metadata of a DNG that is still true of its upright JPEG.

    Empty when it cannot be read: the pixels are worth more than their metadata.
    """
    from PIL import Image  # noqa: PLC0415 - see the module's docstring

    found, kept = Image.Exif(), Image.Exif()
    try:
        with src.open("rb") as file:
            found.load_from_fp(file)
            kept.update(
                {tag: found[tag] for tag in _KEPT_DNG_TAGS if tag in found},
            )
            kept[_ORIENTATION_TAG] = 1
            for ifd in (_EXIF_IFD_TAG, _GPS_IFD_TAG):
                kept.get_ifd(ifd).update(found.get_ifd(ifd))
            return kept.tobytes()
    except ValueError, SyntaxError, KeyError, TypeError:
        return b""


def _libraw_message(exc: Exception) -> str:
    """Return the message of a LibRaw error, which holds it as bytes."""
    match exc.args:
        case (bytes() as message, *_):
            return message.decode("utf-8", errors="replace")
        case _:
            return str(exc)
