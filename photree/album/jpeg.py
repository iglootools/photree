"""
Image-to-JPEG conversion logic.

- HEIC and DNG (ProRAW) files are converted to JPEG by the machine's image
  engine (:mod:`photree.imageengine`), which preserves the EXIF metadata.
- JPEG files are copied as-is. The main-img directory may contain JPEGs because
  some iPhones shoot in JPEG (e.g. when HEIF is disabled in Camera settings, or for
  certain camera modes), and Image Capture preserves the original format.
- Other files (videos, etc.) are skipped.
"""

import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from functools import partial
from pathlib import Path
from typing import Protocol

from photree.album.formats import (
    CONVERT_TO_JPEG_EXTENSIONS,
    COPY_AS_IS_TO_JPEG_EXTENSIONS,
)
from photree.common.fs import file_ext, list_files
from photree.common.parallelism import ParallelResult, run_parallel
from photree.common.progress import FileEnd
from photree.imageengine.engine import UnsupportedImageError
from photree.imageengine.engines import local_image_engine


class JpegAction(StrEnum):
    """What producing the JPEG variant of a browsable image involves."""

    CONVERT = auto()  # HEIC/HEIF/DNG → JPEG
    COPY = auto()  # JPEG/PNG copied as-is
    SKIP = auto()  # no JPEG variant (videos, unknown formats)


def jpeg_action(filename: str) -> JpegAction:
    """Return whether *filename*'s JPEG variant is converted, copied, or skipped."""
    match file_ext(filename):
        case ext if ext in CONVERT_TO_JPEG_EXTENSIONS:
            return JpegAction.CONVERT
        case ext if ext in COPY_AS_IS_TO_JPEG_EXTENSIONS:
            return JpegAction.COPY
        case _:
            return JpegAction.SKIP


def jpeg_name(filename: str) -> str | None:
    """Return the name of *filename*'s JPEG variant, or ``None`` if it has none."""
    match jpeg_action(filename):
        case JpegAction.CONVERT:
            return Path(filename).with_suffix(".jpg").name
        case JpegAction.COPY:
            return filename
        case JpegAction.SKIP:
            return None


class ConvertFile(Protocol):
    """
    Produce the JPEG variant of *src* in *dst_dir*.

    Returns the destination path, or ``None`` when the file was skipped.
    Implementations must be safe to call from worker threads.
    """

    def __call__(  # noqa: DC02 -- a Protocol member, called through ConvertFile
        self,
        src: Path,
        dst_dir: Path,
        /,
    ) -> Path | None:
        """Return the JPEG written, or ``None`` if skipped."""
        ...


def _produce_jpeg(
    src: Path,
    dst_dir: Path,
    *,
    convert: Callable[[Path, Path], object],
) -> Path | None:
    """Shared body of the converters: classify, then convert or copy."""
    target = jpeg_name(src.name)
    if target is None:
        return None
    dst = dst_dir / target
    match jpeg_action(src.name):
        case JpegAction.CONVERT:
            convert(src, dst)
        case _:
            shutil.copy(src, dst)
    return dst


def convert_single_file(src: Path, dst_dir: Path) -> Path | None:
    """
    Convert or copy a single file to the JPEG output directory.

    - HEIC/HEIF/DNG → converted to JPEG (preserves EXIF metadata)
    - JPEG/JPG/PNG → copied as-is
    - Other → skipped (returns None)
    """
    return _produce_jpeg(src, dst_dir, convert=local_image_engine().convert_to_jpeg)


def noop_convert_single(_src: Path, _dst_dir: Path) -> Path | None:
    """No-op converter that skips HEIC-to-JPEG conversion entirely."""
    return None


@dataclass(frozen=True)
class JpegConversionFailure:
    """
    A file whose JPEG variant could not be produced, and the error that stopped it.

    *cause* is ``None`` when the conversion failed without raising.
    """

    filename: str
    cause: Exception | None = None


@dataclass(frozen=True)
class UnsupportedConversion:
    """A file whose format the image engine of identity *engine* cannot read."""

    filename: str
    engine: str


@dataclass(frozen=True)
class RefreshResult:
    """
    The outcome of a JPEG directory refresh.

    *converted* and *copied* count files that actually landed in the
    destination; a file that raised is in *failed* instead, or in *unsupported*
    when nothing is wrong with it but the image engine cannot read its format.
    """

    converted: int
    copied: int
    skipped: int
    failed: tuple[JpegConversionFailure, ...] = ()
    unsupported: tuple[UnsupportedConversion, ...] = ()

    @property
    def success(self) -> bool:
        """Return whether the JPEG variant of every supported file was produced."""
        return not self.failed


def _clear_dir(directory: Path) -> None:
    """Delete the regular files of *directory*, creating it if needed."""
    directory.mkdir(parents=True, exist_ok=True)
    for f in directory.iterdir():
        if f.is_file():
            f.unlink()


def refresh_jpeg_dir(
    src_dir: Path,
    dst_dir: Path,
    *,
    previous_dir: Path | None = None,
    on_file_start: Callable[[str], None] | None = None,
    on_file_end: FileEnd | None = None,
    convert_file: ConvertFile = convert_single_file,
    max_workers: int | None = None,
) -> RefreshResult:
    """
    Rebuild the JPEG directory from the source directory.

    The destination is cleared even when the source is empty or missing, so
    JPEGs of deleted images do not survive the refresh.

    Calls ``on_file_start(filename)`` before and ``on_file_end(filename, success)``
    after each convertible file; files with no JPEG variant are counted as
    skipped without callbacks.

    Conversions run in parallel when *max_workers* > 1, sequentially otherwise
    (the default). Both paths call *convert_file* and record a per-file
    failure instead of abandoning the directory.

    An unsupported image keeps the JPEG it has in *previous_dir*, the directory
    this one replaces: another machine may have made it, and this one cannot.
    """
    if src_dir.is_dir() or dst_dir.is_dir():
        _clear_dir(dst_dir)

    all_files = list_files(src_dir)
    src_files = [f for f in all_files if jpeg_action(f) != JpegAction.SKIP]
    tasks = [
        (filename, partial(convert_file, src_dir / filename, dst_dir))
        for filename in src_files
    ]
    results = (
        run_parallel(
            tasks,
            max_workers=max_workers,
            on_start=on_file_start,
            on_end=on_file_end,
        )
        if max_workers is not None and max_workers > 1
        else _run_sequential(tasks, on_start=on_file_start, on_end=on_file_end)
    )
    summary = _summarize(results, skipped=len(all_files) - len(src_files))
    if previous_dir is not None:
        _keep_jpegs(summary.unsupported, previous_dir, dst_dir)
    return summary


def _keep_jpegs(
    unsupported: Sequence[UnsupportedConversion],
    previous_dir: Path,
    dst_dir: Path,
) -> None:
    """Copy from *previous_dir* the JPEG of each of the *unsupported* images."""
    for image in unsupported:
        name = jpeg_name(image.filename)
        if name is not None and (previous_dir / name).is_file():
            shutil.copy2(previous_dir / name, dst_dir / name)


def _run_sequential(
    tasks: Sequence[tuple[str, Callable[[], Path | None]]],
    *,
    on_start: Callable[[str], None] | None,
    on_end: FileEnd | None,
) -> list[ParallelResult[str, Path | None]]:
    """Run *tasks* one by one, with the same per-file contract as run_parallel."""
    return [_run_one(key, fn, on_start=on_start, on_end=on_end) for key, fn in tasks]


def _run_one(
    key: str,
    fn: Callable[[], Path | None],
    *,
    on_start: Callable[[str], None] | None,
    on_end: FileEnd | None,
) -> ParallelResult[str, Path | None]:
    if on_start:
        on_start(key)
    result = _attempt(key, fn)
    if on_end:
        on_end(key, success=result.success)
    return result


def _attempt(
    key: str,
    fn: Callable[[], Path | None],
) -> ParallelResult[str, Path | None]:
    """
    Return *fn*'s value, or the failure of the file it converts.

    ImageEngineError is an OSError, as are copy failures; anything else is a bug and
    propagates.
    """
    try:
        return ParallelResult(key=key, success=True, value=fn())
    except OSError as exc:
        return ParallelResult(key=key, success=False, exception=exc)


def _summarize(
    results: Sequence[ParallelResult[str, Path | None]],
    *,
    skipped: int,
) -> RefreshResult:
    """
    Count outcomes from the results, not from the plan.

    Tallying before the work runs reports every file as converted even when
    the conversion failed for half of them. A converter returning ``None`` (e.g.
    :func:`noop_convert_single`) skipped the file deliberately.
    """
    landed = [r for r in results if r.success and r.value is not None]
    return RefreshResult(
        converted=sum(1 for r in landed if jpeg_action(r.key) == JpegAction.CONVERT),
        copied=sum(1 for r in landed if jpeg_action(r.key) == JpegAction.COPY),
        skipped=skipped + sum(1 for r in results if r.success and r.value is None),
        failed=tuple(
            JpegConversionFailure(filename=r.key, cause=r.exception)
            for r in results
            if not r.success and not isinstance(r.exception, UnsupportedImageError)
        ),
        unsupported=tuple(
            UnsupportedConversion(filename=r.key, engine=r.exception.engine)
            for r in results
            if isinstance(r.exception, UnsupportedImageError)
        ),
    )
