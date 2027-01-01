"""Batch face detection."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from photree.album.batch.cmd_handler import (
    BatchFailure,
    OnEnd,
    OnStart,
    failures_of,
    run_album_step,
)
from photree.album.derived.faces.detect import (
    FaceAnalyzerFactory,
    MakeThumbnailFn,
    generate_thumbnail,
)
from photree.album.derived.faces.failures import FaceFailure
from photree.album.derived.faces.refresh import plan_face_refresh, refresh_face_data
from photree.album.store.media_source import MediaSourceName


class IncompleteFaceDetectionError(Exception):
    """
    An album whose face detection failed for some of its images.

    *failures* pairs each failed image's media source name with its
    :class:`FaceFailure`; the output layer words them.
    """

    def __init__(
        self,
        failures: tuple[tuple[MediaSourceName, FaceFailure], ...],
    ) -> None:
        """Keep the *failures* that leave the album's face data incomplete."""
        self.failures = failures
        super().__init__(f"face detection failed for {len(failures)} image(s)")


@dataclass(frozen=True)
class BatchDetectFacesResult:
    """Result of batch face detection: how many albums succeeded, and failures."""

    succeeded: int
    failures: tuple[BatchFailure, ...] = ()


def _detect_one(
    album_dir: Path,
    *,
    analyzer_factory: FaceAnalyzerFactory,
    redetect: bool,
    refresh_thumbs: bool,
    dry_run: bool,
    max_workers: int | None,
    make_thumbnail: MakeThumbnailFn,
) -> None:
    if dry_run:
        # Plan only: what the real run would detect, which also reports a
        # corrupt face state as the real run does.
        plan_face_refresh(album_dir, redetect=redetect, refresh_thumbs=refresh_thumbs)
        return
    result = refresh_face_data(
        album_dir,
        analyzer_factory=analyzer_factory,
        redetect=redetect,
        refresh_thumbs=refresh_thumbs,
        max_workers=max_workers,
        make_thumbnail=make_thumbnail,
    )
    # Per-image failures leave the album's face data incomplete: a failure.
    if result.failures:
        raise IncompleteFaceDetectionError(result.failures)


def batch_detect_faces(
    albums: list[Path],
    *,
    analyzer_factory: FaceAnalyzerFactory,
    make_thumbnail: MakeThumbnailFn = generate_thumbnail,
    redetect: bool = False,
    refresh_thumbs: bool = False,
    dry_run: bool = False,
    display_fn: Callable[[Path], str] = lambda p: p.name,
    on_start: OnStart = None,
    on_end: OnEnd = None,
    max_workers: int | None = None,
) -> BatchDetectFacesResult:
    """
    Run face detection on multiple albums with one shared (lazy) model.

    *analyzer_factory* is called only once an album has images to analyse,
    and should memoize the model so every album shares it.
    Calls ``on_start(name)`` before and
    ``on_end(name, error)`` after each album.
    """
    detect = partial(
        _detect_one,
        analyzer_factory=analyzer_factory,
        redetect=redetect,
        refresh_thumbs=refresh_thumbs,
        dry_run=dry_run,
        max_workers=max_workers,
        make_thumbnail=make_thumbnail,
    )
    outcomes = [
        run_album_step(
            album_dir,
            partial(detect, album_dir),
            name=display_fn(album_dir),
            on_start=on_start,
            on_end=on_end,
        )
        for album_dir in albums
    ]
    failures = failures_of(outcomes)
    return BatchDetectFacesResult(
        succeeded=len(albums) - len(failures),
        failures=failures,
    )
