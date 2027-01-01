"""Refresh of an album's face cache: detect new images, prune removed ones."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from photree.album.derived.faces.detect import (
    DetectedFace,
    FaceAnalyzerFactory,
    FaceDetector,
    MakeThumbnailFn,
    ThumbnailResult,
    detect_faces,
    generate_thumbnail,
    thumb_filename,
)
from photree.album.derived.faces.failures import (
    FaceFailure,
    FaceFailureKind,
    FaceFailureStage,
)
from photree.album.derived.faces.protocol import (
    DEFAULT_MODEL_NAME,
    DEFAULT_MODEL_VERSION,
    FaceProcessedKey,
    FaceProcessingState,
    UnsupportedFaceImage,
    UnsupportedFaceImages,
)
from photree.album.derived.faces.store import (
    FaceData,
    filter_face_data,
    has_legacy_face_data,
    load_face_data,
    load_face_state,
    load_unsupported_images,
    merge_face_data,
    save_face_data,
    save_face_state,
    save_unsupported_images,
    thumbs_dir,
)
from photree.album.store.file_matching import dedup_media_dict
from photree.album.store.media_source import MediaKey, MediaSource, MediaSourceName
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.common.filechanges import derived_change
from photree.common.fs import list_files
from photree.common.parallelism import ParallelResult, run_parallel
from photree.common.progress import FileEnd
from photree.foundation.metadata_io import InvalidMetadataError
from photree.imageengine.engine import UnsupportedImageError
from photree.imageengine.engines import local_image_engine


@dataclass(frozen=True)
class FaceSourceRefreshResult:
    """The outcome of refreshing one media source's face data: counts and failures."""

    processed: int  # images successfully analysed (failures excluded)
    skipped: int  # images already up to date
    faces_detected: int
    failures: tuple[FaceFailure, ...] = ()
    unsupported: tuple[str, ...] = ()
    """The names of the images the image engine cannot read, tried now or before."""

    @property
    def failed(self) -> int:
        """Return the number of images that could not be analysed."""
        return len(self.failures)

    @property
    def changed(self) -> bool:
        """Return whether any image was analysed or failed."""
        return self.processed > 0 or self.failed > 0


@dataclass(frozen=True)
class FaceRefreshResult:
    """The outcome of refreshing an album's face data, per media source name."""

    by_media_source: tuple[tuple[MediaSourceName, FaceSourceRefreshResult], ...]

    @property
    def total_faces(self) -> int:
        """Return the number of faces detected across every media source."""
        return sum(r.faces_detected for _, r in self.by_media_source)

    @property
    def changed(self) -> bool:
        """Return whether any media source's refresh changed something."""
        return any(r.changed for _, r in self.by_media_source)

    @property
    def failures(self) -> tuple[tuple[MediaSourceName, FaceFailure], ...]:
        """``(media_source, failure)`` pairs across every source."""
        return tuple(
            (name, failure)
            for name, result in self.by_media_source
            for failure in result.failures
        )


def refresh_face_data(
    album_dir: Path,
    *,
    analyzer_factory: FaceAnalyzerFactory | None = None,
    model_name: str = DEFAULT_MODEL_NAME,
    model_version: str = DEFAULT_MODEL_VERSION,
    redetect: bool = False,
    refresh_thumbs: bool = False,
    on_source_start: Callable[[str], None] | None = None,
    on_source_end: FileEnd | None = None,
    max_workers: int | None = None,
    make_thumbnail: MakeThumbnailFn = generate_thumbnail,
) -> FaceRefreshResult:
    """
    Refresh the face data of each media source.

    Face detection is an injected capability. When *analyzer_factory* is
    ``None`` no detector is available and face detection is skipped entirely;
    the composition root (CLI) is responsible for injecting one. The factory
    is invoked lazily — only once a source actually has images to process —
    and may memoize its result to share one analyzer across albums.

    *redetect* detects every image again, reusing each thumbnail whose
    original is unchanged; *refresh_thumbs* regenerates every thumbnail from
    its original and detects every image again.

    An image the image engine does not support is recorded, and not tried again
    until it changes or the engine does.

    *make_thumbnail* writes the JPEG detection reads; tests pass one that
    needs no image engine.
    """
    sources = discover_media_sources(album_dir)
    if not sources or analyzer_factory is None:
        return FaceRefreshResult(by_media_source=())

    engine = local_image_engine().identity
    results = [
        (
            ms.name,
            _refresh_source(
                album_dir,
                ms,
                get_analyzer=analyzer_factory,
                model_name=model_name,
                model_version=model_version,
                redetect=redetect,
                refresh_thumbs=refresh_thumbs,
                on_source_start=on_source_start,
                on_source_end=on_source_end,
                max_workers=max_workers,
                make_thumbnail=make_thumbnail,
                engine=engine,
            ),
        )
        for ms in sources
    ]

    return FaceRefreshResult(by_media_source=tuple(results))


@dataclass(frozen=True)
class FaceSourcePlan:
    """What one media source's face refresh does, decided before any detection."""

    existing_state: FaceProcessingState
    current_files: Mapping[MediaKey, str]  # key -> orig filename
    # Those the same image engine has tried, which have not changed since.
    unsupported: Mapping[MediaKey, UnsupportedFaceImage]
    unsupported_changed: bool
    keys_to_process: tuple[MediaKey, ...]
    stale_keys: frozenset[MediaKey]
    model_changed: bool
    # Every image is detected again, so the old face data is neither read
    # nor kept: --redetect-faces, or a file in the legacy format.
    rebuild: bool

    @property
    def current_keys(self) -> frozenset[MediaKey]:
        """Return the keys of every image the source holds."""
        return frozenset(self.current_files)

    @property
    def is_noop(self) -> bool:
        """Return whether the refresh would neither detect, prune nor rebuild."""
        return (
            not self.keys_to_process
            and not self.stale_keys
            and not self.rebuild
            and not self.unsupported_changed
        )


@dataclass(frozen=True)
class FaceRefreshPlan:
    """What a face refresh does to each media source, by media source name."""

    by_media_source: tuple[tuple[MediaSourceName, FaceSourcePlan], ...]


def plan_face_refresh(
    album_dir: Path,
    *,
    model_name: str = DEFAULT_MODEL_NAME,
    model_version: str = DEFAULT_MODEL_VERSION,
    redetect: bool = False,
    refresh_thumbs: bool = False,
) -> FaceRefreshPlan:
    """
    Decide which images of each media source a face refresh detects again.

    Reads the face state and the originals' mtimes, and writes nothing:
    what a dry run of :func:`refresh_face_data` reports, which plans each
    source the same way as it reaches it. Raises
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` for a
    corrupt face state, unless *redetect* or *refresh_thumbs*.
    """
    engine = local_image_engine().identity
    return FaceRefreshPlan(
        by_media_source=tuple(
            (
                ms.name,
                _plan_source(
                    album_dir,
                    ms,
                    model_name=model_name,
                    model_version=model_version,
                    redetect=redetect,
                    refresh_thumbs=refresh_thumbs,
                    engine=engine,
                ),
            )
            for ms in discover_media_sources(album_dir)
        ),
    )


def _plan_source(
    album_dir: Path,
    ms: MediaSource,
    *,
    model_name: str,
    model_version: str,
    redetect: bool,
    refresh_thumbs: bool,
    engine: str,
) -> FaceSourcePlan:
    # A regenerated thumbnail is only read by detection: without
    # re-detecting, an unchanged image would keep its old thumbnail.
    redetect = redetect or refresh_thumbs
    existing_state = _load_existing_state(album_dir, ms, redetect=redetect)
    rebuild = redetect or has_legacy_face_data(album_dir, ms.name)
    current_files = _scan_current_images(album_dir, ms)
    model_changed = _model_version_changed(existing_state, model_name, model_version)
    recorded = load_unsupported_images(album_dir, ms.name)
    unsupported = (
        _still_unsupported(recorded, current_files, album_dir / ms.orig_img_dir)
        if recorded is not None and recorded.engine == engine and not redetect
        else {}
    )
    return FaceSourcePlan(
        existing_state=existing_state,
        current_files=current_files,
        unsupported=unsupported,
        unsupported_changed=(
            recorded is not None and recorded.images.keys() != unsupported.keys()
        ),
        keys_to_process=tuple(
            key
            for key in keys_needing_processing(
                current_files,
                album_dir / ms.orig_img_dir,
                existing_state,
                model_changed=model_changed,
                redetect=rebuild,
            )
            if key not in unsupported
        ),
        stale_keys=frozenset(existing_state.processed_keys) - frozenset(current_files),
        model_changed=model_changed,
        rebuild=rebuild,
    )


def _still_unsupported(
    recorded: UnsupportedFaceImages,
    current_files: Mapping[MediaKey, str],
    orig_dir: Path,
) -> dict[MediaKey, UnsupportedFaceImage]:
    """Return the *recorded* images that are still there, and have not changed."""
    return {
        key: image
        for key, image in recorded.images.items()
        if current_files.get(key) == image.file_name
        and (orig_dir / image.file_name).stat().st_mtime == image.mtime
    }


def _load_existing_state(
    album_dir: Path,
    ms: MediaSource,
    *,
    redetect: bool,
) -> FaceProcessingState:
    """
    Load the source's face state, empty when absent.

    A corrupt state raises, unless *redetect*: re-detection rebuilds the
    state, so it starts from an empty one instead. A readable state is still
    used then, for the thumbnails it lets the refresh reuse.
    """
    try:
        return load_face_state(album_dir, ms.name) or FaceProcessingState()
    except InvalidMetadataError:
        if redetect:
            return FaceProcessingState()
        else:
            raise


def _refresh_source(
    album_dir: Path,
    ms: MediaSource,
    *,
    get_analyzer: FaceAnalyzerFactory,
    model_name: str,
    model_version: str,
    redetect: bool,
    refresh_thumbs: bool,
    on_source_start: Callable[[str], None] | None,
    on_source_end: FileEnd | None,
    max_workers: int | None,
    make_thumbnail: MakeThumbnailFn,
    engine: str,
) -> FaceSourceRefreshResult:
    if on_source_start:
        on_source_start(ms.name)

    plan = _plan_source(
        album_dir,
        ms,
        model_name=model_name,
        model_version=model_version,
        redetect=redetect,
        refresh_thumbs=refresh_thumbs,
        engine=engine,
    )
    result = (
        planned_result(plan)
        if plan.is_noop
        else _detect_and_save(
            album_dir,
            ms,
            plan,
            get_analyzer=get_analyzer,
            refresh_thumbs=refresh_thumbs,
            model_name=model_name,
            model_version=model_version,
            max_workers=max_workers,
            make_thumbnail=make_thumbnail,
            engine=engine,
        )
    )

    if on_source_end:
        on_source_end(ms.name, success=not result.failures)
    return result


def _detect_and_save(
    album_dir: Path,
    ms: MediaSource,
    plan: FaceSourcePlan,
    *,
    get_analyzer: FaceAnalyzerFactory,
    refresh_thumbs: bool,
    model_name: str,
    model_version: str,
    max_workers: int | None,
    make_thumbnail: MakeThumbnailFn,
    engine: str,
) -> FaceSourceRefreshResult:
    """Run detection for the planned keys, then persist the merged results."""
    new_faces, new_state_keys, failures, refused = _run_detection(
        album_dir,
        ms,
        plan.current_files,
        list(plan.keys_to_process),
        existing_state=plan.existing_state,
        refresh_thumbs=refresh_thumbs or plan.model_changed,
        get_analyzer=get_analyzer,
        max_workers=max_workers,
        make_thumbnail=make_thumbnail,
    )

    unsupported = {
        **plan.unsupported,
        **_unsupported_images(
            refused,
            plan.current_files,
            album_dir / ms.orig_img_dir,
        ),
    }
    # The thumbnail of an image that is unsupported since it changed shows the old one.
    _delete_stale_thumbnails(
        thumbs_dir(album_dir, ms.name),
        {*plan.stale_keys, *refused},
    )
    save_unsupported_images(
        album_dir,
        ms.name,
        UnsupportedFaceImages(engine=engine, images=unsupported)
        if unsupported
        else None,
    )
    _save_updated_state(
        album_dir,
        ms,
        (
            FaceData.empty()
            if plan.rebuild
            else load_face_data(album_dir, ms.name) or FaceData.empty()
        ),
        plan.existing_state,
        current_keys=set(plan.current_keys),
        keys_to_process=list(plan.keys_to_process),
        stale_keys=set(plan.stale_keys),
        new_faces=new_faces,
        new_state_keys=new_state_keys,
        model_name=model_name,
        model_version=model_version,
    )

    return FaceSourceRefreshResult(
        # Only keys that made it into the state were analysed: a key that
        # failed is retried on the next refresh and must not count as done.
        processed=len(new_state_keys),
        skipped=len(plan.current_keys) - len(plan.keys_to_process),
        faces_detected=len(new_faces),
        failures=failures,
        unsupported=tuple(image.file_name for image in unsupported.values()),
    )


def _unsupported_images(
    keys: tuple[MediaKey, ...],
    current_files: Mapping[MediaKey, str],
    orig_dir: Path,
) -> dict[MediaKey, UnsupportedFaceImage]:
    return {
        key: UnsupportedFaceImage(
            mtime=(orig_dir / current_files[key]).stat().st_mtime,
            file_name=current_files[key],
        )
        for key in keys
    }


def _scan_current_images(album_dir: Path, ms: MediaSource) -> dict[MediaKey, str]:
    """Scan ``orig-img/`` and return deduplicated ``{key: filename}`` mapping."""
    return dedup_media_dict(
        list_files(album_dir / ms.orig_img_dir),
        ms.img_extensions,
        ms.key_fn,
    )


def _model_version_changed(
    state: FaceProcessingState,
    model_name: str,
    model_version: str,
) -> bool:
    return state.model_name != model_name or state.model_version != model_version


def keys_needing_processing(
    current_files: Mapping[MediaKey, str],
    orig_dir: Path,
    state: FaceProcessingState,
    *,
    model_changed: bool,
    redetect: bool,
) -> list[MediaKey]:
    """
    Return the sorted keys of *current_files* that need face detection.

    Every key when *redetect* or *model_changed*; otherwise only the keys
    :func:`needs_processing` selects.
    """
    if redetect or model_changed:
        return sorted(current_files.keys())

    return sorted(
        key
        for key, filename in current_files.items()
        if needs_processing(key, filename, orig_dir, state)
    )


def needs_processing(
    key: MediaKey,
    filename: str,
    orig_dir: Path,
    state: FaceProcessingState,
) -> bool:
    """
    Return whether the image *key* needs face detection.

    True when *state* has no entry for it, or when its file in *orig_dir*
    exists with an mtime other than the recorded one.
    """
    entry = state.processed_keys.get(key)
    if entry is None:
        return True
    file_path = orig_dir / filename
    return file_path.is_file() and entry.mtime != file_path.stat().st_mtime


def _run_detection(
    album_dir: Path,
    ms: MediaSource,
    current_files: Mapping[MediaKey, str],
    keys_to_process: list[MediaKey],
    *,
    existing_state: FaceProcessingState,
    refresh_thumbs: bool,
    get_analyzer: FaceAnalyzerFactory,
    max_workers: int | None,
    make_thumbnail: MakeThumbnailFn,
) -> tuple[
    list[DetectedFace],
    dict[MediaKey, FaceProcessedKey],
    tuple[FaceFailure, ...],
    tuple[MediaKey, ...],
]:
    """Return ``(new_faces, new_state_keys, failures, unsupported keys)``."""
    thumb_dir = thumbs_dir(album_dir, ms.name)
    thumb_results, thumb_failures, unsupported = _generate_thumbnails(
        keys_to_process,
        current_files,
        album_dir / ms.orig_img_dir,
        thumb_dir,
        existing_state=existing_state,
        regenerate=refresh_thumbs,
        max_workers=max_workers,
        make_thumbnail=make_thumbnail,
    )

    # No thumbnails means nothing to detect (e.g. only stale keys to prune) —
    # avoid loading the model in that case.
    if not thumb_results:
        return ([], {}, thumb_failures, unsupported)

    analyzer = get_analyzer()
    detection_results = [
        detect_single(tr, album_dir / ms.orig_img_dir, analyzer) for tr in thumb_results
    ]

    new_faces = [
        face for faces, _, _ in detection_results if faces is not None for face in faces
    ]
    new_state_keys = {
        tr.key: state_key
        for tr, (_, state_key, _) in zip(thumb_results, detection_results, strict=True)
        if state_key is not None
    }

    return (
        new_faces,
        new_state_keys,
        (
            *thumb_failures,
            *(failure for _, _, failure in detection_results if failure is not None),
        ),
        unsupported,
    )


def detect_single(
    tr: ThumbnailResult,
    orig_dir: Path,
    analyzer: FaceDetector,
) -> tuple[list[DetectedFace] | None, FaceProcessedKey | None, FaceFailure | None]:
    """
    Detect the faces of one image, carrying a failure out instead of raising.

    Detection is best-effort per image — one unreadable file must not abandon
    the album — but the reason is carried out rather than dropped, so the
    caller can tell the user which image failed and why. Only the errors an
    unreadable or undecodable image raises (``OSError``, ``ValueError``) are
    carried: any other is a defect, and propagates rather than turning into
    one opaque failure per image.
    """
    try:
        detected = detect_faces(tr.key, tr.thumb_path, analyzer)
        mtime = (orig_dir / tr.file_name).stat().st_mtime
    except (OSError, ValueError) as exc:
        return (
            None,
            None,
            FaceFailure(
                key=tr.key,
                stage=FaceFailureStage.DETECTION,
                kind=FaceFailureKind.ERROR,
                cause=exc,
            ),
        )
    else:
        state_key = FaceProcessedKey(
            mtime=mtime,
            file_name=tr.file_name,
            face_count=len(detected.faces),
            orig_width=tr.orig_width,
            orig_height=tr.orig_height,
            thumb_width=detected.thumb_width,
            thumb_height=detected.thumb_height,
        )
        return (detected.faces, state_key, None)


def _keys_needing_thumbnail(
    keys: list[MediaKey],
    current_files: Mapping[MediaKey, str],
    orig_dir: Path,
    thumb_dir: Path,
    *,
    existing_state: FaceProcessingState,
    regenerate: bool,
) -> list[MediaKey]:
    return [
        key
        for key in keys
        if regenerate
        or not (thumb_dir / thumb_filename(key)).is_file()
        or needs_processing(key, current_files[key], orig_dir, existing_state)
    ]


def _generate_new_thumbnails(
    keys: list[MediaKey],
    current_files: Mapping[MediaKey, str],
    orig_dir: Path,
    thumb_dir: Path,
    *,
    max_workers: int | None,
    make_thumbnail: MakeThumbnailFn,
) -> list[ParallelResult[MediaKey, ThumbnailResult]]:
    """Generate thumbnails for *keys* in parallel (converting is CPU-bound)."""
    tasks: list[tuple[MediaKey, Callable[[], ThumbnailResult]]] = [
        (
            key,
            partial(
                make_thumbnail,
                key,
                current_files[key],
                orig_dir / current_files[key],
                thumb_dir / thumb_filename(key),
            ),
        )
        for key in keys
    ]
    return run_parallel(tasks, max_workers=max_workers) if tasks else []


def _thumbnail_failure(
    key: MediaKey,
    kind: FaceFailureKind,
    cause: Exception | None = None,
) -> FaceFailure:
    return FaceFailure(key, FaceFailureStage.THUMBNAIL, kind, cause)


def _generate_thumbnails(
    keys: list[MediaKey],
    current_files: Mapping[MediaKey, str],
    orig_dir: Path,
    thumb_dir: Path,
    *,
    existing_state: FaceProcessingState,
    regenerate: bool,
    max_workers: int | None,
    make_thumbnail: MakeThumbnailFn,
) -> tuple[list[ThumbnailResult], tuple[FaceFailure, ...], tuple[MediaKey, ...]]:
    """
    Generate (or reuse) thumbnails for *keys*.

    A key whose thumbnail fails used to vanish from the returned list, so the
    image was never analysed and never counted — indistinguishable from one
    that had no faces. Every failure is returned instead, and last, the keys of
    the images the image engine does not support.
    """
    derived_change(thumb_dir)
    thumb_dir.mkdir(parents=True, exist_ok=True)

    needs_thumb = _keys_needing_thumbnail(
        keys,
        current_files,
        orig_dir,
        thumb_dir,
        existing_state=existing_state,
        regenerate=regenerate,
    )
    generated = _generate_new_thumbnails(
        needs_thumb,
        current_files,
        orig_dir,
        thumb_dir,
        max_workers=max_workers,
        make_thumbnail=make_thumbnail,
    )
    reused = [
        reuse_thumbnail(
            key,
            current_files[key],
            thumb_dir / thumb_filename(key),
            existing_state.processed_keys.get(key),
        )
        for key in keys
        if key not in needs_thumb
    ]

    return (
        [
            *_successes(generated),
            *(tr for tr in reused if isinstance(tr, ThumbnailResult)),
        ],
        (*_failures(generated), *(f for f in reused if isinstance(f, FaceFailure))),
        tuple(
            pr.key
            for pr in generated
            if isinstance(pr.exception, UnsupportedImageError)
        ),
    )


def _successes(
    generated: list[ParallelResult[MediaKey, ThumbnailResult]],
) -> list[ThumbnailResult]:
    return [pr.value for pr in generated if pr.success and pr.value is not None]


def _failures(
    generated: list[ParallelResult[MediaKey, ThumbnailResult]],
) -> list[FaceFailure]:
    return [
        (
            _thumbnail_failure(pr.key, FaceFailureKind.ERROR, pr.exception)
            if pr.exception is not None
            else _thumbnail_failure(pr.key, FaceFailureKind.NO_THUMBNAIL)
        )
        for pr in generated
        if not (pr.success and pr.value is not None)
        and not isinstance(pr.exception, UnsupportedImageError)
    ]


def reuse_thumbnail(
    key: MediaKey,
    file_name: str,
    thumb_path: Path,
    previous: FaceProcessedKey | None,
) -> ThumbnailResult | FaceFailure:
    """
    Build a ThumbnailResult for an existing thumbnail, or record why not.

    Original dimensions come from the previous processing state: a thumbnail is
    only reused for a key that was already processed at the same mtime, so the
    original has not changed. Writing 0x0 instead (as before) corrupted the
    bounding-box scaling for every re-detected image. The thumbnail is not
    read here: detection decodes it, and records an unreadable one as failed.
    """
    if previous is None:
        return _thumbnail_failure(key, FaceFailureKind.NO_PREVIOUS_STATE)
    else:
        return ThumbnailResult(
            key=key,
            file_name=file_name,
            thumb_path=thumb_path,
            orig_width=previous.orig_width,
            orig_height=previous.orig_height,
        )


def _delete_stale_thumbnails(thumb_dir: Path, stale_keys: set[MediaKey]) -> None:
    for key in stale_keys:
        stale_thumb = thumb_dir / thumb_filename(key)
        if stale_thumb.is_file():
            stale_thumb.unlink()


def _save_updated_state(
    album_dir: Path,
    ms: MediaSource,
    existing_data: FaceData,
    existing_state: FaceProcessingState,
    *,
    current_keys: set[MediaKey],
    keys_to_process: list[MediaKey],
    stale_keys: set[MediaKey],
    new_faces: list[DetectedFace],
    new_state_keys: dict[MediaKey, FaceProcessedKey],
    model_name: str,
    model_version: str,
) -> None:
    keep_keys = current_keys - set(keys_to_process) - stale_keys

    retained_data = filter_face_data(existing_data, keep_keys=keep_keys)
    new_data = _faces_to_face_data(new_faces) if new_faces else FaceData.empty()
    merged_data = merge_face_data(retained_data, new_data)

    retained_state_keys = {
        k: v for k, v in existing_state.processed_keys.items() if k in keep_keys
    }
    updated_state = FaceProcessingState(
        model_name=model_name,
        model_version=model_version,
        processed_keys={**retained_state_keys, **new_state_keys},
    )

    save_face_data(album_dir, ms.name, merged_data)
    save_face_state(album_dir, ms.name, updated_state)


def planned_result(plan: FaceSourcePlan) -> FaceSourceRefreshResult:
    """
    Return the counts *plan* leads to, before any detection runs.

    The result of a no-op refresh, and what a dry run reports: every image
    the plan detects counts as processed, and none has failed yet.
    """
    return FaceSourceRefreshResult(
        processed=len(plan.keys_to_process),
        skipped=len(plan.current_keys) - len(plan.keys_to_process),
        faces_detected=0,
        unsupported=tuple(image.file_name for image in plan.unsupported.values()),
    )


def _faces_to_face_data(faces: list[DetectedFace]) -> FaceData:
    import numpy as np  # noqa: PLC0415 - numpy, kept out of CLI startup

    return FaceData(
        keys=np.array([f.key for f in faces], dtype=np.str_),
        face_indices=np.array([f.face_index for f in faces], dtype=np.int32),
        det_scores=np.array([f.det_score for f in faces], dtype=np.float32),
        bboxes=np.stack([f.bbox for f in faces]).astype(np.float32),
        landmarks=np.stack([f.landmarks for f in faces]).astype(np.float32),
        embeddings=np.stack([f.embedding for f in faces]).astype(np.float32),
    )
