"""Fakes injected in place of real dependencies (docs/guidelines/testing.md)."""

import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from typer.testing import CliRunner, Result  # noqa: TID251 - wrapped by invoke_cli

from photree.album.cli.runtime import AlbumRuntime, RunImportFn, widen
from photree.album.derived.faces.detect import MakeThumbnailFn, ThumbnailResult
from photree.album.derived.faces.protocol import EMBEDDING_DIM
from photree.album.derived.jpeg import ConvertFile, jpeg_name
from photree.album.exif import read_exif_timestamps_by_file
from photree.album.importer import album_import
from photree.album.refresh import RefreshFn, refresh_album_derived_data
from photree.album.regroup.split import ReadTimestampsFn
from photree.album.store.media_source import MediaKey
from photree.cli import app
from photree.cli.collections_update import plan_collections_update
from photree.cli.gallery_refresh import refresh_changed_albums, refresh_changed_gallery
from photree.clihelpers.runtime import Runtime
from photree.common.sysdeps import SystemDependency, WhichFn
from photree.imageengine.engine import ImageEngine, UnsupportedImageError
from photree.imageengine.sips import SipsEngine

FAKE_HOME = Path("/nonexistent/photree-test-home")
"""A home directory that does not exist: no config file, no Image Capture dir."""


def fake_which(*present: SystemDependency) -> WhichFn:
    """Return a ``which`` that finds *present* and nothing else."""
    names = {str(dependency) for dependency in present}
    return lambda name: f"/usr/bin/{name}" if name in names else None


def fake_runtime(
    *present: SystemDependency,
    image_engine: ImageEngine | None = None,
    cpu_count: int = 2,
) -> Runtime:
    """
    Return a CLI runtime on which only *present* are installed.

    Nothing of the developer's machine leaks in: the home directory does not
    exist, the environment is empty, and the platform config directories
    hold nothing, so only a ``--config`` the test passes is read. The working
    directory stays the process's (see :attr:`Runtime.cwd`).

    Pass it as ``invoke_cli(args, runtime=fake_runtime(...))``. A command
    that gets past the gate and then shells out still runs the real binary,
    or fails with ``FileNotFoundError`` where it is missing; either way, the
    fake media files of a test fail to convert.

    What a command requires is that of *image_engine*, ``sips`` by default, on
    every system. The conversions themselves are those of this machine's.
    """
    return Runtime(
        image_engine=image_engine if image_engine is not None else SipsEngine(),
        which=fake_which(*present),
        home=lambda: FAKE_HOME,
        environ={},
        user_config_dir=lambda app: str(FAKE_HOME / "user-config" / app),
        site_config_dir=lambda app: str(FAKE_HOME / "site-config" / app),
        cpu_count=lambda: cpu_count,
        refresh_gallery=refresh_changed_gallery,
        refresh_albums=refresh_changed_albums,
        plan_collections_update=plan_collections_update,
    )


def real_exiftool_runtime() -> Runtime:
    """
    Return :func:`fake_runtime` with every dependency, exiftool the real one.

    For a test whose check runs exiftool: the other binaries stay fakes.
    """
    runtime = fake_runtime(*SystemDependency)

    def which(name: str) -> str | None:
        return shutil.which(name) if name == "exiftool" else runtime.which(name)

    return replace(runtime, which=which)


def read_written_timestamps(files: list[Path]) -> list[tuple[Path, datetime]]:
    """
    Read as capture time the ISO timestamp a file starts with, in place of EXIF.

    A test writes when a photo was taken as its content, on its first line. A
    file starting with anything else has no capture time.
    """
    lines = [(f, f.read_text(encoding="utf-8").partition("\n")[0]) for f in files]
    return [(f, datetime.fromisoformat(line)) for f, line in lines if line[:2] == "20"]


def fake_album_runtime(
    *present: SystemDependency,
    run_import: RunImportFn = album_import.run_import,
    refresh: RefreshFn = refresh_album_derived_data,
    read_timestamps: ReadTimestampsFn = read_exif_timestamps_by_file,
) -> AlbumRuntime:
    """:func:`fake_runtime` with fakes in place of the album operations given."""
    return replace(
        widen(fake_runtime(*present)),
        run_import=run_import,
        refresh=refresh,
        read_timestamps=read_timestamps,
    )


@dataclass(frozen=True)
class FakeFace:
    """An insightface ``Face`` with what photree reads, and no optional models."""

    det_score: float
    bbox: np.ndarray
    kps: np.ndarray
    embedding: np.ndarray


class FakeFaceDetector:
    """Stands in for a prepared ``FaceAnalysis``: one face in every image."""

    def get(self, img: np.ndarray) -> list[Any]:  # noqa: ARG002 - FaceDetector's signature
        """Return one face, whatever the image."""
        return [
            FakeFace(
                det_score=0.9,
                bbox=np.array([1, 2, 30, 40], dtype=np.float32),
                kps=np.zeros((5, 2), dtype=np.float32),
                embedding=np.ones(EMBEDDING_DIM, dtype=np.float32),
            ),
        ]


FAKE_THUMBNAIL_SIZE = (64, 48)
"""The ``(width, height)`` of a thumbnail :func:`fake_make_thumbnail` writes."""

FAKE_ORIGINAL_SIZE = (4032, 3024)
"""The ``(width, height)`` :func:`fake_make_thumbnail` reports for an original."""


def fake_make_thumbnail(
    *,
    broken: frozenset[str] = frozenset(),
    unsupported: frozenset[str] = frozenset(),
) -> MakeThumbnailFn:
    """
    Return a thumbnailer that needs no image engine: a black JPEG for every key.

    Keys in *broken* get a file that is not an image, which detection then
    reports as failed, and those in *unsupported* none.
    """

    def make(key: MediaKey, file_name: str, src: Path, dst: Path) -> ThumbnailResult:
        if key in unsupported:
            raise UnsupportedImageError(path=src, detail="unsupported", engine="fake")
        dst.parent.mkdir(parents=True, exist_ok=True)
        width, height = FAKE_THUMBNAIL_SIZE
        if key in broken:
            dst.write_bytes(b"not a jpeg")
        else:
            cv2.imwrite(str(dst), np.zeros((height, width, 3), dtype=np.uint8))
        orig_width, orig_height = FAKE_ORIGINAL_SIZE
        return ThumbnailResult(
            key=key,
            file_name=file_name,
            thumb_path=dst,
            orig_width=orig_width,
            orig_height=orig_height,
        )

    return make


def fake_face_runtime(*, broken: frozenset[str] = frozenset()) -> AlbumRuntime:
    """
    Return an album runtime with every dependency and fake face detection.

    Detection finds one face per image, on thumbnails written without ``sips``
    (:func:`fake_make_thumbnail`, *broken* passed on).
    """
    return replace(
        widen(fake_runtime(*SystemDependency)),
        face_analyzer_factory=FakeFaceDetector,
        make_face_thumbnail=fake_make_thumbnail(broken=broken),
    )


ALL_DEPS_RUNTIME = fake_runtime(*SystemDependency)
"""Every system dependency installed: the gate passes."""

ALL_DEPS_WHICH = fake_which(*SystemDependency)
"""A ``which`` that finds every system dependency."""


def invoke_cli(
    args: Sequence[str],
    *,
    runtime: Runtime = ALL_DEPS_RUNTIME,
    answers: str | None = None,
) -> Result:
    """
    Run ``photree`` with *args* on *runtime*, every dependency installed by default.

    The only way tests run the CLI: invoked without a runtime, a command falls
    back to the real one and reads the developer's ``PATH``, home directory
    and config file. ``typer.testing.CliRunner`` is banned elsewhere (ruff
    TID251) so that no test can skip it. *answers* is what the user types.
    """
    return CliRunner().invoke(app, args, obj=runtime, input=answers)


WRITTEN_TIMESTAMPS_RUNTIME = fake_album_runtime(
    *SystemDependency,
    read_timestamps=read_written_timestamps,
)
"""Every dependency installed, and :func:`read_written_timestamps` for EXIF."""


@dataclass(frozen=True)
class RecordingAlbumsRefresh:
    """
    A ``refresh_albums`` port that records the albums and refreshes nothing.

    The real one detects faces, which the fake photos of a test have not.
    """

    succeeds: bool = True
    refreshed: list[tuple[Path, ...]] = field(default_factory=list)

    def __call__(self, _runtime: Runtime, albums: tuple[Path, ...]) -> bool:
        """Record *albums*, and return what the test asked for."""
        self.refreshed.append(albums)
        return self.succeeds


class FakeExifTool:
    """
    Stands in for a running ``ExifToolHelper``: a fixed timestamp per file name.

    *timestamps* maps a file's name (not its path) to an exiftool-formatted
    ``DateTimeOriginal`` (``2024:07:14 10:00:00``); files it does not name
    have no date tag.
    """

    def __init__(self, timestamps: Mapping[str, str]) -> None:
        """Build the fake from the timestamp of each file name."""
        self.timestamps = dict(timestamps)

    def get_tags(self, files: list[str], tags: list[str]) -> list[dict[str, object]]:  # noqa: ARG002 - ExifTagReader's signature
        """Return each file's ``EXIF:DateTimeOriginal``, or no tag at all."""
        return [
            {
                "SourceFile": f,
                **(
                    {"EXIF:DateTimeOriginal": self.timestamps[Path(f).name]}
                    if Path(f).name in self.timestamps
                    else {}
                ),
            }
            for f in files
        ]


def noop_convert(_src: Path, _dst_dir: Path) -> Path | None:
    """Convert nothing: a ``ConvertFile`` that keeps ``sips`` off fake HEIC files."""
    return None


def copy_convert_single(src: Path, dst_dir: Path) -> Path | None:
    """
    Copy each file as-is under its JPEG name, as a ``ConvertFile`` without ``sips``.

    For tests on platforms without ``sips``: HEIC and DNG files are copied
    unconverted, so the output is not true JPEG.
    """
    target = jpeg_name(src.name)
    if target is None:
        return None
    dst = dst_dir / target
    shutil.copy(src, dst)
    return dst


def refusing_convert(*unsupported: str, engine: str) -> ConvertFile:
    """
    Return :func:`copy_convert_single`, for an image engine that refuses some files.

    *unsupported* are their names, and *engine* the identity it refuses them under.
    """

    def convert(src: Path, dst_dir: Path, /) -> Path | None:
        if src.name in unsupported:
            raise UnsupportedImageError(path=src, detail="unsupported", engine=engine)
        return copy_convert_single(src, dst_dir)

    return convert
