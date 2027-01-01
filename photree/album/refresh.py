"""Refresh of an album's derived data: media IDs, browsable dirs, JPEGs, caches."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from photree.album.check.browsable import (
    check_browsable_dir,
    filter_live_photo_extras,
)
from photree.album.check.jpeg import check_source_jpegs
from photree.album.check.media_metadata import check_media_metadata
from photree.album.derived.bounds import refresh_bounds
from photree.album.derived.browsable import (
    compute_browsable_files,
    refresh_browsable_dir,
)
from photree.album.derived.derived_dir import drop_leftover_builds, rebuilt_dir
from photree.album.derived.exif_cache.refresh import refresh_exif_cache
from photree.album.derived.exif_cache.store import drop_stale_exif_caches
from photree.album.derived.faces.detect import FaceAnalyzerFactory
from photree.album.derived.faces.failures import FaceFailure
from photree.album.derived.faces.refresh import refresh_face_data
from photree.album.derived.faces.store import drop_stale_face_data
from photree.album.derived.jpeg import (
    ConvertFile,
    JpegConversionFailure,
    convert_single_file,
    refresh_jpeg_dir,
)
from photree.album.derived.live_photo import (
    augment_browsable_img_with_live_photo_videos,
    compute_live_photo_videos,
)
from photree.album.id import generate_media_id
from photree.album.store.file_matching import scan_media_keys
from photree.album.store.media_metadata import (
    MediaMetadata,
    MediaSourceMediaMetadata,
    load_media_metadata,
    save_media_metadata,
)
from photree.album.store.media_source import (
    KeyFn,
    MediaKey,
    MediaSource,
    MediaSourceName,
)
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.needs_rebuild import (
    UnsupportedImages,
    drop_stale_marks,
    mark_for_rebuild,
    mark_rebuilt,
    mark_unsupported,
    needs_rebuild,
    rebuild_is_due,
)
from photree.common.exif import ExifTagReader
from photree.common.fs import list_files
from photree.foundation.ids import MediaId
from photree.foundation.linking import LinkMode
from photree.imageengine.engines import local_image_engine


@dataclass(frozen=True)
class FaceRefreshStep:
    """The face step of an album refresh, and how far it redetects."""

    redetect: bool = False
    refresh_thumbs: bool = False


@dataclass(frozen=True)
class AlbumRefreshPlan:
    """
    The steps a refresh of one album takes, decided before any is carried out.

    Each tuple names the media sources whose directory the step rebuilds:
    ``{name}-img/``, ``{name}-vid/`` and ``{name}-jpg/``. *media_ids* says
    whether the media IDs are reconciled with the archive. The EXIF cache step
    always runs, and the face step whenever *faces* is set: each re-reads only
    the files whose mtime changed, which the rebuilds before it change, so they
    choose their files as they run.
    """

    browsable_img: tuple[MediaSourceName, ...] = ()
    browsable_vid: tuple[MediaSourceName, ...] = ()
    jpeg: tuple[MediaSourceName, ...] = ()
    media_ids: bool = False
    force_exif_cache: bool = False
    faces: FaceRefreshStep | None = None


@dataclass(frozen=True)
class AlbumRefreshResult:
    """
    The outcome of a refresh, with the per-file failures it survived.

    Carries them so a caller can report them. A JPEG that failed to convert
    leaves a gap in ``{name}-jpg/`` that is otherwise invisible until the next
    ``album check``; an image whose face detection failed is silently missing
    from face clustering.

    An image the machine's engine does not support is no failure: the album
    records it (:mod:`photree.album.derived.unsupported`).

    Both failure fields are ``(media_source_name, failure)`` pairs; *plan* is
    the plan the refresh carried out.
    """

    plan: AlbumRefreshPlan = field(default_factory=AlbumRefreshPlan)
    jpeg_failures: tuple[tuple[MediaSourceName, JpegConversionFailure], ...] = ()
    face_failures: tuple[tuple[MediaSourceName, FaceFailure], ...] = ()

    @property
    def success(self) -> bool:
        """Return whether no JPEG conversion or face detection failed."""
        return not self.jpeg_failures and not self.face_failures


@dataclass(frozen=True)
class ReconcileResult:
    """
    The media IDs after reconciling them with the keys present on disk.

    *updated* maps each media ID to its key; the counts are the keys that
    got a new ID and the IDs dropped because their key is gone.
    """

    updated: dict[MediaId, MediaKey]
    new_count: int
    removed_count: int


@dataclass(frozen=True)
class MediaSourceRefreshResult:
    """The media IDs one media source gained and lost, for images and videos."""

    new_images: int
    new_videos: int
    removed_images: int
    removed_videos: int
    reassigned: int = 0
    """Items given a new ID because an earlier item of the album held theirs."""

    @property
    def changed(self) -> bool:
        """Return whether any media ID was added, removed or reassigned."""
        return (
            self.new_images > 0
            or self.new_videos > 0
            or self.removed_images > 0
            or self.removed_videos > 0
            or self.reassigned > 0
        )


@dataclass(frozen=True)
class RefreshResult:
    """The outcome of refreshing an album's media IDs, per media source name."""

    by_media_source: tuple[tuple[MediaSourceName, MediaSourceRefreshResult], ...]

    @property
    def changed(self) -> bool:
        """Return whether any media source's media IDs changed."""
        return any(r.changed for _, r in self.by_media_source)


def _reconcile(
    existing: dict[MediaId, MediaKey],
    current_keys: set[MediaKey],
    *,
    new_id: Callable[[], MediaId] = generate_media_id,
) -> ReconcileResult:
    existing_keys = set(existing.values())
    new_keys = sorted(current_keys - existing_keys)
    stale_keys = existing_keys - current_keys

    updated = {
        **{uuid: key for uuid, key in existing.items() if key in current_keys},
        **{new_id(): key for key in new_keys},
    }

    return ReconcileResult(
        updated=updated,
        new_count=len(new_keys),
        removed_count=len(stale_keys),
    )


def _refresh_media_source(
    album_dir: Path,
    ms: MediaSource,
    existing_ms: MediaSourceMediaMetadata,
    *,
    new_id: Callable[[], MediaId],
) -> tuple[MediaSourceMediaMetadata, MediaSourceRefreshResult]:
    img = _reconcile(
        existing_ms.images,
        scan_media_keys(album_dir / ms.orig_img_dir, ms.img_extensions, ms.key_fn),
        new_id=new_id,
    )
    vid = _reconcile(
        existing_ms.videos,
        scan_media_keys(album_dir / ms.orig_vid_dir, ms.vid_extensions, ms.key_fn),
        new_id=new_id,
    )

    return (
        MediaSourceMediaMetadata(images=img.updated, videos=vid.updated),
        MediaSourceRefreshResult(
            new_images=img.new_count,
            new_videos=vid.new_count,
            removed_images=img.removed_count,
            removed_videos=vid.removed_count,
        ),
    )


def _reassign_duplicate_ids(
    metadata: MediaMetadata,
    *,
    new_id: Callable[[], MediaId],
) -> tuple[MediaMetadata, dict[MediaSourceName, int]]:
    """
    Give a new ID to every item whose ID an earlier item of the album holds.

    Order is media source, then images before videos, then file order. Returns
    the metadata and the number of IDs reassigned per media source.
    """
    slots = [
        (name, is_video, uuid)
        for name, ms_meta in metadata.media_sources.items()
        for is_video, ids in ((False, ms_meta.images), (True, ms_meta.videos))
        for uuid in ids
    ]
    first_slot = {uuid: i for i, (_, _, uuid) in reversed(list(enumerate(slots)))}
    duplicates = {
        (name, is_video, uuid)
        for i, (name, is_video, uuid) in enumerate(slots)
        if first_slot[uuid] != i
    }

    def remint(
        name: MediaSourceName,
        ids: dict[MediaId, MediaKey],
        *,
        is_video: bool,
    ) -> dict[MediaId, MediaKey]:
        return {
            (new_id() if (name, is_video, uuid) in duplicates else uuid): key
            for uuid, key in ids.items()
        }

    return (
        MediaMetadata(
            media_sources={
                name: MediaSourceMediaMetadata(
                    images=remint(name, ms_meta.images, is_video=False),
                    videos=remint(name, ms_meta.videos, is_video=True),
                )
                for name, ms_meta in metadata.media_sources.items()
            },
        ),
        {
            name: sum(1 for owner, _, _ in duplicates if owner == name)
            for name in metadata.media_sources
        },
    )


def refresh_media_metadata(
    album_dir: Path,
    *,
    new_id: Callable[[], MediaId] = generate_media_id,
) -> RefreshResult:
    """
    Bring the media IDs in sync with the files on disk.

    Assigns new UUIDs (from *new_id*) to media files not yet tracked, removes
    stale entries for files no longer on disk, and gives a new UUID to each
    item whose UUID another item of the album already holds, which ``album
    check`` reports as a duplicate ID.
    """
    existing = load_media_metadata(album_dir) or MediaMetadata()
    sources = discover_media_sources(album_dir)

    refreshed = [
        (
            ms.name,
            *_refresh_media_source(
                album_dir,
                ms,
                existing.media_sources.get(ms.name, MediaSourceMediaMetadata()),
                new_id=new_id,
            ),
        )
        for ms in sources
    ]

    updated, reassigned = _reassign_duplicate_ids(
        MediaMetadata(media_sources={name: meta for name, meta, _ in refreshed}),
        new_id=new_id,
    )
    save_media_metadata(album_dir, updated)

    return RefreshResult(
        by_media_source=tuple(
            (name, replace(result, reassigned=reassigned[name]))
            for name, _, result in refreshed
        ),
    )


def plan_album_refresh(
    album_dir: Path,
    *,
    link_mode: LinkMode,
    force_browsable: bool = False,
    force_jpeg: bool = False,
    force_exif_cache: bool = False,
    faces: FaceRefreshStep | None = None,
) -> AlbumRefreshPlan:
    """
    Decide the steps a refresh of *album_dir* takes, reading only.

    1. **Browsable dirs** (``{name}-img/``, ``{name}-vid/``), when forced,
       marked as having to be rebuilt, or stale by
       ``check_browsable_dir`` (no checksum, fast file-listing check).
    2. **JPEG dirs** (``{name}-jpg/``), when forced, marked, stale
       by ``check_jpeg_dir`` (file presence check), or when step 1 rebuilds
       the source's img dir: the presence check cannot see an image whose
       content changed under the same name.
    3. **Media IDs**, when ``check_media_metadata`` finds them out of sync.
    4. **EXIF cache** and 5. **face detection**, which always run (faces
       only when *faces* is set), each with its own per-file mtime gate.

    What a dry run returns: :func:`refresh_album_derived_data` carries out
    the same plan. *link_mode* is resolved by the caller (CLI option or
    ``gallery.yaml``): looking up the gallery is the CLI layer's job.
    """
    media_sources = discover_media_sources(album_dir)
    browsable_img = tuple(
        ms.name
        for ms in media_sources
        if force_browsable
        or needs_rebuild(album_dir, ms.img_dir)
        or not _browsable_img_is_fresh(album_dir, ms, link_mode=link_mode)
    )
    return AlbumRefreshPlan(
        browsable_img=browsable_img,
        browsable_vid=tuple(
            ms.name
            for ms in media_sources
            if force_browsable
            or needs_rebuild(album_dir, ms.vid_dir)
            or not _browsable_is_fresh(
                album_dir,
                ms.orig_vid_dir,
                ms.edit_vid_dir,
                ms.vid_dir,
                extensions=ms.vid_extensions,
                key_fn=ms.key_fn,
                link_mode=link_mode,
            )
        ),
        jpeg=tuple(
            ms.name
            for ms in media_sources
            if _jpeg_dir_is_due(
                album_dir,
                ms,
                force=force_jpeg,
                img_rebuilt=ms.name in browsable_img,
            )
        ),
        media_ids=not check_media_metadata(
            album_dir,
            media_sources=media_sources,
        ).in_sync,
        force_exif_cache=force_exif_cache,
        faces=faces,
    )


def _jpeg_dir_is_due(
    album_dir: Path,
    ms: MediaSource,
    *,
    force: bool,
    img_rebuilt: bool,
) -> bool:
    """
    Tell whether ``{name}-jpg/`` is rebuilt, once ``{name}-img/`` is in place.

    Only from an img dir that exists then: one that exists now, or one the
    rebuild creates because the archive holds images. One that only lacks
    images this machine's image engine does not support is not rebuilt for them.
    """
    img_dir = album_dir / ms.img_dir
    return (
        img_rebuilt and (img_dir.is_dir() or bool(_browsable_img_files(album_dir, ms)))
    ) or (
        img_dir.is_dir()
        and (
            force
            or rebuild_is_due(
                album_dir,
                ms.jpg_dir,
                engine=local_image_engine().identity,
            )
            or not check_source_jpegs(album_dir, ms).success
        )
    )


def _browsable_img_files(album_dir: Path, ms: MediaSource) -> list[tuple[str, Path]]:
    """Return the files a rebuild puts in ``{name}-img/``, as ``(name, source dir)``."""
    return compute_browsable_files(
        album_dir / ms.orig_img_dir,
        album_dir / ms.edit_img_dir,
        ms.img_extensions,
        ms.key_fn,
    )


def refresh_album_derived_data(
    album_dir: Path,
    *,
    link_mode: LinkMode,
    max_workers: int | None = None,
    exiftool: ExifTagReader | None = None,
    analyzer_factory: FaceAnalyzerFactory | None = None,
    force_browsable: bool = False,
    force_jpeg: bool = False,
    force_exif_cache: bool = False,
    convert_file: ConvertFile | None = None,
    redetect_faces: bool = False,
    refresh_face_thumbs: bool = False,
) -> AlbumRefreshResult:
    """
    Refresh an album's derived data, skipping each step that is up to date.

    Plans the refresh with :func:`plan_album_refresh` (the ``force_*`` flags
    bypass a step's check), then carries the plan out with
    :func:`carry_out_album_refresh`. Face detection is planned only when an
    *analyzer_factory* is given.

    A shared *exiftool* instance and a memoized *analyzer_factory* can be
    passed to amortize startup cost across albums in batch operations.
    """
    plan = plan_album_refresh(
        album_dir,
        link_mode=link_mode,
        force_browsable=force_browsable,
        force_jpeg=force_jpeg,
        force_exif_cache=force_exif_cache,
        faces=(
            FaceRefreshStep(redetect=redetect_faces, refresh_thumbs=refresh_face_thumbs)
            if analyzer_factory is not None
            else None
        ),
    )
    return carry_out_album_refresh(
        album_dir,
        plan,
        link_mode=link_mode,
        max_workers=max_workers,
        exiftool=exiftool,
        analyzer_factory=analyzer_factory,
        convert_file=convert_file or convert_single_file,
    )


def carry_out_album_refresh(
    album_dir: Path,
    plan: AlbumRefreshPlan,
    *,
    link_mode: LinkMode,
    max_workers: int | None = None,
    exiftool: ExifTagReader | None = None,
    analyzer_factory: FaceAnalyzerFactory | None = None,
    convert_file: ConvertFile = convert_single_file,
) -> AlbumRefreshResult:
    """
    Carry out *plan*'s steps in order, returning the plan and its failures.

    The browsable and JPEG steps build each directory out of sight and swap it
    in (:mod:`photree.album.derived.derived_dir`). They mark it for rebuild beforehand,
    and clear the mark once every file is in place
    (:mod:`photree.album.store.needs_rebuild`); the marks and the
    caches no media source owns any more are dropped first.
    """
    media_sources = discover_media_sources(album_dir)
    by_name = {ms.name: ms for ms in media_sources}
    drop_leftover_builds(album_dir)
    drop_stale_marks(
        album_dir,
        (d for ms in media_sources for d in (ms.img_dir, ms.vid_dir, ms.jpg_dir)),
    )
    dropped_caches = drop_stale_exif_caches(album_dir, by_name)
    drop_stale_face_data(album_dir, by_name)
    for name in plan.browsable_img:
        _rebuild_browsable_img(album_dir, by_name[name], link_mode)
    for name in plan.browsable_vid:
        _rebuild_browsable_vid(album_dir, by_name[name], link_mode)
    jpeg_failures = tuple(
        (name, failure)
        for name in plan.jpeg
        for failure in _rebuild_jpeg_dir(
            album_dir,
            by_name[name],
            max_workers=max_workers,
            convert_file=convert_file,
        )
    )
    if plan.media_ids:
        refresh_media_metadata(album_dir)
    exif = refresh_exif_cache(
        album_dir,
        exiftool=exiftool,
        force=plan.force_exif_cache,
    )
    refresh_bounds(album_dir, exif_changed=exif.changed or dropped_caches)
    faces = (
        refresh_face_data(
            album_dir,
            analyzer_factory=analyzer_factory,
            redetect=plan.faces.redetect,
            refresh_thumbs=plan.faces.refresh_thumbs,
            max_workers=max_workers,
        )
        if plan.faces is not None
        else None
    )
    return AlbumRefreshResult(
        plan=plan,
        jpeg_failures=jpeg_failures,
        face_failures=faces.failures if faces is not None else (),
    )


def _rebuild_browsable_img(
    album_dir: Path,
    ms: MediaSource,
    link_mode: LinkMode,
) -> None:
    """Rebuild ``{name}-img/``, plus Live Photo companion videos for iOS."""
    mark_for_rebuild(album_dir, ms.img_dir)
    with rebuilt_dir(album_dir, ms.img_dir) as img_dir:
        refresh_browsable_dir(
            album_dir / ms.orig_img_dir,
            album_dir / ms.edit_img_dir,
            img_dir,
            media_extensions=ms.img_extensions,
            key_fn=ms.key_fn,
            link_mode=link_mode,
            link_dir=album_dir / ms.img_dir,
        )
        if ms.is_ios:
            augment_browsable_img_with_live_photo_videos(
                album_dir / ms.orig_img_dir,
                album_dir / ms.edit_img_dir,
                img_dir,
                img_extensions=ms.img_extensions,
                vid_extensions=ms.vid_extensions,
                key_fn=ms.key_fn,
                link_mode=link_mode,
                link_dir=album_dir / ms.img_dir,
            )
    mark_rebuilt(album_dir, ms.img_dir)


def _rebuild_browsable_vid(
    album_dir: Path,
    ms: MediaSource,
    link_mode: LinkMode,
) -> None:
    """Rebuild ``{name}-vid/``."""
    mark_for_rebuild(album_dir, ms.vid_dir)
    with rebuilt_dir(album_dir, ms.vid_dir) as vid_dir:
        refresh_browsable_dir(
            album_dir / ms.orig_vid_dir,
            album_dir / ms.edit_vid_dir,
            vid_dir,
            media_extensions=ms.vid_extensions,
            key_fn=ms.key_fn,
            link_mode=link_mode,
            link_dir=album_dir / ms.vid_dir,
        )
    mark_rebuilt(album_dir, ms.vid_dir)


def _browsable_is_fresh(
    album_dir: Path,
    orig_subdir: str,
    edit_subdir: str,
    browsable_subdir: str,
    *,
    extensions: frozenset[str],
    key_fn: KeyFn,
    link_mode: LinkMode,
) -> bool:
    orig = album_dir / orig_subdir
    return not orig.is_dir() or (  # no archive → nothing to refresh
        check_browsable_dir(
            orig,
            album_dir / edit_subdir,
            album_dir / browsable_subdir,
            media_extensions=extensions,
            key_fn=key_fn,
            link_mode=link_mode,
            checksum=False,  # fast: file listing only, no content hashing
        ).success
    )


def _browsable_img_is_fresh(
    album_dir: Path,
    ms: MediaSource,
    *,
    link_mode: LinkMode,
) -> bool:
    """
    Tell whether the browsable img dir is up to date.

    For iOS media sources, accounts for Live Photo companion videos that
    are expected to be present in the browsable img dir alongside images.
    """
    orig = album_dir / ms.orig_img_dir
    if not orig.is_dir():
        return True

    result = check_browsable_dir(
        orig,
        album_dir / ms.edit_img_dir,
        album_dir / ms.img_dir,
        media_extensions=ms.img_extensions,
        key_fn=ms.key_fn,
        link_mode=link_mode,
        checksum=False,
    )
    if not ms.is_ios:
        return result.success

    # For iOS, filter Live Photo videos from the "extra" list and verify
    # they are all present in the browsable dir.
    live_videos = _live_photo_vid_filenames(album_dir, ms)
    browsable_files = frozenset(list_files(album_dir / ms.img_dir))
    return (
        filter_live_photo_extras(result, live_videos).success
        and live_videos <= browsable_files
    )


def _live_photo_vid_filenames(album_dir: Path, ms: MediaSource) -> frozenset[str]:
    videos = compute_live_photo_videos(
        album_dir / ms.orig_img_dir,
        album_dir / ms.edit_img_dir,
        ms.img_extensions,
        ms.vid_extensions,
        ms.key_fn,
    )
    return frozenset(name for name, _ in videos)


def _rebuild_jpeg_dir(
    album_dir: Path,
    ms: MediaSource,
    *,
    max_workers: int | None,
    convert_file: ConvertFile,
) -> tuple[JpegConversionFailure, ...]:
    """
    Rebuild ``{name}-jpg/``, returning the files that could not be converted.

    The directory stays marked for rebuild unless every file converted, so
    rm-upstream never reads a JPEG that failed to convert as one the user
    deleted. The mark records the unsupported images, when nothing else is missing.
    """
    mark_for_rebuild(album_dir, ms.jpg_dir)
    with rebuilt_dir(album_dir, ms.jpg_dir) as jpg_dir:
        result = refresh_jpeg_dir(
            album_dir / ms.img_dir,
            jpg_dir,
            previous_dir=album_dir / ms.jpg_dir,
            convert_file=convert_file,
            max_workers=max_workers,
        )
    match (result.failed, result.unsupported):
        case ((), ()):
            mark_rebuilt(album_dir, ms.jpg_dir)
        case ((), (first, *_)):
            mark_unsupported(
                album_dir,
                ms.jpg_dir,
                UnsupportedImages(
                    engine=first.engine,
                    files=tuple(image.filename for image in result.unsupported),
                ),
            )
        case _:
            pass  # a later refresh converts every file again
    return result.failed


# What callers that refresh an album take, so a test can pass a fake refresh.
type RefreshFn = Callable[..., AlbumRefreshResult]
