"""Batch refresh of albums' derived data."""

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from photree.album.faces.detect import (
    FaceAnalyzerFactory,
    memoized_face_analyzer_factory,
)
from photree.album.refresh import (
    AlbumRefreshResult,
    RefreshFn,
    refresh_album_derived_data,
)
from photree.albums.cmd_handler import (
    BatchFailure,
    DescribeErrorFn,
    OnEnd,
    OnStart,
    describe_step_error,
    failures_of,
    run_album_step,
)
from photree.common.exif import ExifTagReader, exiftool_session
from photree.common.sysdeps import WhichFn
from photree.foundation.linking import LinkMode


@dataclass(frozen=True)
class BatchRefreshResult:
    """Result of batch refresh: how many albums were refreshed, and failures."""

    refreshed: int
    failures: tuple[BatchFailure, ...] = ()


class IncompleteRefreshError(Exception):
    """
    An album that refreshed, but only in part: see *result*'s failures.

    *result* carries the JPEG conversions and face detections that failed;
    the output layer words them.
    """

    def __init__(self, result: AlbumRefreshResult) -> None:
        """Keep the refresh *result* whose failures make it incomplete."""
        self.result = result
        super().__init__("derived data refreshed only in part")


@dataclass(frozen=True)
class _RefreshOptions:
    dry_run: bool
    force_browsable: bool
    force_jpeg: bool
    force_exif_cache: bool
    redetect_faces: bool
    refresh_face_thumbs: bool
    max_workers: int | None


def _refresh_one(
    album_dir: Path,
    opts: _RefreshOptions,
    exiftool: ExifTagReader | None,
    analyzer_factory: FaceAnalyzerFactory,
    *,
    link_mode_for: Callable[[Path], LinkMode],
    faces_enabled_for: Callable[[Path], bool],
    refresh: RefreshFn,
) -> None:
    result = refresh(
        album_dir,
        link_mode=link_mode_for(album_dir),
        exiftool=exiftool,
        analyzer_factory=analyzer_factory if faces_enabled_for(album_dir) else None,
        force_browsable=opts.force_browsable,
        force_jpeg=opts.force_jpeg,
        force_exif_cache=opts.force_exif_cache,
        redetect_faces=opts.redetect_faces,
        refresh_face_thumbs=opts.refresh_face_thumbs,
        dry_run=opts.dry_run,
        max_workers=opts.max_workers,
    )
    # A JPEG that failed to convert leaves a gap in {name}-jpg/, and an image
    # whose face detection failed is missing from clustering. The album
    # refreshed, but not completely — report it as failed so the run does not
    # exit 0 on a partial result.
    if not result.success:
        raise IncompleteRefreshError(result)


def batch_refresh(
    albums: list[Path],
    *,
    link_mode_for: Callable[[Path], LinkMode],
    faces_enabled_for: Callable[[Path], bool],
    dry_run: bool = False,
    force_browsable: bool = False,
    force_jpeg: bool = False,
    force_exif_cache: bool = False,
    redetect_faces: bool = False,
    refresh_face_thumbs: bool = False,
    display_fn: Callable[[Path], str] = lambda p: p.name,
    on_start: OnStart = None,
    on_end: OnEnd = None,
    refresh: RefreshFn = refresh_album_derived_data,
    which: WhichFn = shutil.which,
    max_workers: int | None = None,
    describe_error: DescribeErrorFn = describe_step_error,
) -> BatchRefreshResult:
    """
    Refresh all derived data for multiple albums.

    Calls ``on_start(name)`` before and
    ``on_end(name, success, error_labels)`` after each album.

    A shared exiftool and a memoized face analyzer factory are reused across
    albums (the model loads once, on the first album with images to detect).

    *link_mode_for* gives each album's link mode; the CLI layer resolves it
    (from ``gallery.yaml``), since albums of one batch need not share a
    gallery. It is called inside the album's step, so a corrupt
    ``gallery.yaml`` fails that album rather than the batch.
    *faces_enabled_for* says, the same way, whether an album's refresh
    detects faces (its gallery's ``faces-enabled``); an album it disables
    never loads the face model.

    An album that refreshed only in part fails with an
    :class:`IncompleteRefreshError`, which *describe_error* words.

    *refresh* refreshes one album; tests pass a fake. *which* finds exiftool.
    """
    opts = _RefreshOptions(
        dry_run,
        force_browsable,
        force_jpeg,
        force_exif_cache,
        redetect_faces,
        refresh_face_thumbs,
        max_workers,
    )
    analyzer_factory = memoized_face_analyzer_factory()
    with exiftool_session(which=which) as exiftool:
        outcomes = [
            run_album_step(
                album_dir,
                partial(
                    _refresh_one,
                    album_dir,
                    opts,
                    exiftool,
                    analyzer_factory,
                    link_mode_for=link_mode_for,
                    faces_enabled_for=faces_enabled_for,
                    refresh=refresh,
                ),
                name=display_fn(album_dir),
                on_start=on_start,
                on_end=on_end,
                describe_error=describe_error,
            )
            for album_dir in albums
        ]
    failures = failures_of(outcomes)
    return BatchRefreshResult(refreshed=len(albums) - len(failures), failures=failures)
