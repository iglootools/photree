"""
rm-upstream fix operation.

Deleting a file from a browsable directory (``{name}-img/``, ``{name}-jpg/``,
``{name}-vid/``) is how a user curates an album; ``rm-upstream`` propagates
those deletions back to the archive. Every source is planned before anything is
deleted, so a refusal leaves the album untouched. Which directories are trusted
as a signal, and what ``force`` overrides, is in docs/internals.md, Carrying
deletions back to the archive.
"""

from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.album.derived import browsable as browsable_module
from photree.album.derived.jpeg import jpeg_name
from photree.album.fix.helpers import require_archive
from photree.album.formats import IMG_EXTENSIONS
from photree.album.store.file_matching import find_files_by_key
from photree.album.store.media_source import MediaKey, MediaSource, MediaSourceName
from photree.album.store.needs_rebuild import needs_rebuild, read_unsupported
from photree.common.filechanges import delete_files
from photree.common.fs import list_files


class MediaKind(StrEnum):
    """Which half of an archive, images or videos, a refusal is about."""

    IMAGES = auto()
    VIDEOS = auto()


class SignalSkipReason(StrEnum):
    """Why a browsable directory was not used as a deletion signal."""

    MISSING = auto()  # the directory does not exist
    NO_EXPECTED_FILES = auto()  # exists, but holds none it should


@dataclass(frozen=True)
class RmUpstreamSkip:
    """A browsable directory ignored as a deletion signal, and why."""

    media_source: MediaSourceName
    directory: str  # album-relative, e.g. "main-jpg"
    reason: SignalSkipReason


class RmUpstreamRefusedError(ValueError):
    """
    Propagating deletions would remove every item of an archive.

    Raised before anything is deleted. Pass ``force`` to proceed.
    """

    def __init__(
        self,
        media_source: MediaSourceName,
        kind: MediaKind,
        key_count: int,
    ) -> None:
        """Build the error from the media source, the media kind and its key count."""
        self.media_source = media_source
        self.kind = kind
        self.key_count = key_count
        super().__init__(
            f"rm-upstream would delete all {key_count} {kind} of media source "
            f"{media_source!r}",
        )


class RmUpstreamRebuildNeededError(ValueError):
    """
    A signal directory has to be rebuilt: a refresh failed or was interrupted.

    Raised before anything is deleted, whatever ``force`` says: the files
    missing from *directories* were never written, so they are not deletions.
    Refreshing the album rebuilds the directories, except those also in
    *unsupported*: they lack the JPEGs of images the image engine cannot read.
    """

    def __init__(
        self,
        media_source: MediaSourceName,
        directories: tuple[str, ...],
        unsupported: tuple[str, ...] = (),
    ) -> None:
        """Build the error from the media source and the directories to rebuild."""
        self.media_source = media_source
        self.directories = directories
        self.unsupported = unsupported
        super().__init__(
            f"{', '.join(directories)} of media source {media_source!r} "
            "have to be rebuilt: a refresh failed or was interrupted",
        )


@dataclass(frozen=True)
class RmUpstreamHeicResult:
    """The image files rm-upstream removed, per directory: jpg, img, edit and orig."""

    removed_jpeg: tuple[str, ...]
    removed_browsable: tuple[str, ...]
    removed_rendered: tuple[str, ...]
    removed_orig: tuple[str, ...]


@dataclass(frozen=True)
class RmUpstreamMovResult:
    """The video files rm-upstream removed, per directory: edit and orig."""

    removed_rendered: tuple[str, ...]
    removed_orig: tuple[str, ...]


@dataclass(frozen=True)
class RmUpstreamResult:
    """The outcome of rm-upstream for one media source, with the signals skipped."""

    heic: RmUpstreamHeicResult
    mov: RmUpstreamMovResult
    skipped: tuple[RmUpstreamSkip, ...] = ()


@dataclass(frozen=True)
class _Signal:
    """Keys a browsable directory says were deleted, or why it was ignored."""

    keys: frozenset[MediaKey] = frozenset()
    skip: RmUpstreamSkip | None = None


@dataclass(frozen=True)
class RmUpstreamPlan:
    """Keys to delete for one media source, computed without touching disk."""

    ms: MediaSource
    image_keys: frozenset[MediaKey]
    video_keys: frozenset[MediaKey]
    archive_image_keys: frozenset[MediaKey]
    archive_video_keys: frozenset[MediaKey]
    skipped: tuple[RmUpstreamSkip, ...]
    dirs_to_rebuild: tuple[str, ...]
    unsupported_dirs: tuple[str, ...] = ()
    """Those of *dirs_to_rebuild* that only lack images the engine cannot read."""

    def rebuild_needed(self) -> RmUpstreamRebuildNeededError | None:
        """Return the error to raise if a signal dir has to be rebuilt, else None."""
        return (
            RmUpstreamRebuildNeededError(
                self.ms.name,
                self.dirs_to_rebuild,
                self.unsupported_dirs,
            )
            if self.dirs_to_rebuild
            else None
        )

    def refusal(self) -> RmUpstreamRefusedError | None:
        """Return the error to raise if this plan would empty an archive, else None."""
        wipes = [
            (kind, archive)
            for kind, keys, archive in (
                (MediaKind.IMAGES, self.image_keys, self.archive_image_keys),
                (MediaKind.VIDEOS, self.video_keys, self.archive_video_keys),
            )
            if archive and archive <= keys
        ]
        return (
            RmUpstreamRefusedError(self.ms.name, wipes[0][0], len(wipes[0][1]))
            if wipes
            else None
        )


def _signal_skip(
    ms: MediaSource,
    directory: Path,
    subdir: str,
    *,
    expected: frozenset[MediaKey],
    present: frozenset[MediaKey],
    require_expected: bool,
    force: bool,
) -> RmUpstreamSkip | None:
    """
    Return why *directory* cannot be trusted as a deletion signal, if so.

    With *require_expected* (derived dirs), a directory holding none of its
    *expected* entries is not trusted either, unless *force*.
    """
    if not directory.is_dir():
        return RmUpstreamSkip(ms.name, subdir, SignalSkipReason.MISSING)
    elif require_expected and expected and not (expected & present) and not force:
        return RmUpstreamSkip(ms.name, subdir, SignalSkipReason.NO_EXPECTED_FILES)
    else:
        return None


def _deleted_keys(
    ms: MediaSource,
    directory: Path,
    subdir: str,
    *,
    expected: frozenset[MediaKey],
    present: frozenset[MediaKey],
    force: bool,
    require_expected: bool = False,
) -> _Signal:
    """Return the *expected* keys missing from *present*, or why the dir is skipped."""
    skip = _signal_skip(
        ms,
        directory,
        subdir,
        expected=expected,
        present=present,
        require_expected=require_expected,
        force=force,
    )
    return _Signal(skip=skip) if skip is not None else _Signal(keys=expected - present)


def _keys_in(directory: Path, ms: MediaSource) -> frozenset[MediaKey]:
    return frozenset(ms.key_fn(f) for f in list_files(directory))


def _plan_images(
    album_dir: Path,
    ms: MediaSource,
    *,
    force: bool,
) -> tuple[_Signal, _Signal]:
    """Signals from ``{name}-img/`` (vs. the archive) and ``{name}-jpg/`` (vs. img)."""
    key_fn = ms.key_fn
    img_files = list_files(album_dir / ms.img_dir)
    archive_keys = frozenset(
        key_fn(filename)
        for filename, _ in browsable_module.compute_browsable_files(
            album_dir / ms.orig_img_dir,
            album_dir / ms.edit_img_dir,
            IMG_EXTENSIONS,
            key_fn,
        )
    )
    keys_with_jpeg = frozenset(key_fn(f) for f in img_files if jpeg_name(f) is not None)
    return (
        _deleted_keys(
            ms,
            album_dir / ms.img_dir,
            ms.img_dir,
            expected=archive_keys,
            present=frozenset(key_fn(f) for f in img_files),
            force=force,
        ),
        _deleted_keys(
            ms,
            album_dir / ms.jpg_dir,
            ms.jpg_dir,
            expected=keys_with_jpeg,
            present=_keys_in(album_dir / ms.jpg_dir, ms),
            force=force,
            require_expected=True,
        ),
    )


def _plan_videos(album_dir: Path, ms: MediaSource, *, force: bool) -> _Signal:
    """
    Signal from ``{name}-vid/``, compared by key with ``orig-vid/``.

    By key, so that edited videos (e.g. ``IMG_E0001.MOV``) are matched to
    their originals (``IMG_0001.MOV``).
    """
    return _deleted_keys(
        ms,
        album_dir / ms.vid_dir,
        ms.vid_dir,
        expected=_keys_in(album_dir / ms.orig_vid_dir, ms),
        present=_keys_in(album_dir / ms.vid_dir, ms),
        force=force,
    )


def plan_rm_upstream(
    album_dir: Path,
    ms: MediaSource,
    *,
    force: bool = False,
) -> RmUpstreamPlan:
    """
    Plan the keys to delete from *ms*'s browsable directories, without deleting.

    With *force*, a ``{name}-jpg/`` holding none of its expected JPEGs is still
    used as a signal. Raises
    :class:`~photree.album.fix.helpers.MissingArchiveError` when a std source
    has no archive directory.
    """
    require_archive(album_dir, ms)
    from_img, from_jpg = _plan_images(album_dir, ms, force=force)
    from_vid = _plan_videos(album_dir, ms, force=force)
    signals = (from_img, from_jpg, from_vid)
    return RmUpstreamPlan(
        ms=ms,
        image_keys=from_img.keys | from_jpg.keys,
        video_keys=from_vid.keys,
        archive_image_keys=_keys_in(album_dir / ms.orig_img_dir, ms),
        archive_video_keys=_keys_in(album_dir / ms.orig_vid_dir, ms),
        skipped=tuple(sig.skip for sig in signals if sig.skip is not None),
        dirs_to_rebuild=tuple(
            subdir
            for subdir in (ms.img_dir, ms.jpg_dir, ms.vid_dir)
            if needs_rebuild(album_dir, subdir)
        ),
        unsupported_dirs=(
            (ms.jpg_dir,) if read_unsupported(album_dir, ms.jpg_dir) is not None else ()
        ),
    )


def check_rm_upstream_plans(plans: list[RmUpstreamPlan], *, force: bool) -> None:
    """
    Raise the first refusal among *plans*.

    :class:`RmUpstreamRebuildNeededError` is raised whatever *force* says,
    :class:`RmUpstreamRefusedError` only without *force*.
    """
    rebuild_needed = next(
        (err for plan in plans if (err := plan.rebuild_needed()) is not None),
        None,
    )
    if rebuild_needed is not None:
        raise rebuild_needed
    refusal = next((err for plan in plans if (err := plan.refusal()) is not None), None)
    if refusal is not None and not force:
        raise refusal


def _files_with_keys(
    keys: frozenset[MediaKey],
    directory: Path,
    ms: MediaSource,
) -> tuple[str, ...]:
    return tuple(find_files_by_key(set(keys), directory, ms.key_fn)) if keys else ()


def resolve_rm_upstream(album_dir: Path, plan: RmUpstreamPlan) -> RmUpstreamResult:
    """
    Return the files *plan* deletes in each directory, without deleting any.

    Every variant of the planned keys, browsable and archive alike: the
    result a run reports, and what :func:`apply_rm_upstream` deletes.
    """
    ms = plan.ms
    images = plan.image_keys
    videos = plan.video_keys
    return RmUpstreamResult(
        heic=RmUpstreamHeicResult(
            removed_jpeg=_files_with_keys(images, album_dir / ms.jpg_dir, ms),
            removed_browsable=_files_with_keys(images, album_dir / ms.img_dir, ms),
            removed_rendered=_files_with_keys(images, album_dir / ms.edit_img_dir, ms),
            removed_orig=_files_with_keys(images, album_dir / ms.orig_img_dir, ms),
        ),
        mov=RmUpstreamMovResult(
            removed_rendered=_files_with_keys(videos, album_dir / ms.edit_vid_dir, ms),
            removed_orig=_files_with_keys(videos, album_dir / ms.orig_vid_dir, ms),
        ),
        skipped=plan.skipped,
    )


def _deletions(
    ms: MediaSource,
    files: RmUpstreamResult,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """
    Return the files *files* deletes, per album-relative directory, in order.

    Browsable directories first, then the archive: a failure partway keeps
    the archive's copies, and the next run, which sees the same deletions in
    the browsable directories, finishes the work.
    """
    return (
        (ms.jpg_dir, files.heic.removed_jpeg),
        (ms.img_dir, files.heic.removed_browsable),
        (ms.edit_img_dir, files.heic.removed_rendered),
        (ms.orig_img_dir, files.heic.removed_orig),
        (ms.edit_vid_dir, files.mov.removed_rendered),
        (ms.orig_vid_dir, files.mov.removed_orig),
    )


def rm_upstream_paths(ms: MediaSource, files: RmUpstreamResult) -> frozenset[str]:
    """Return the album-relative path of every file *files* deletes."""
    return frozenset(
        f"{directory}/{name}"
        for directory, names in _deletions(ms, files)
        for name in names
    )


def apply_rm_upstream(
    album_dir: Path,
    ms: MediaSource,
    files: RmUpstreamResult,
) -> None:
    """Delete the *files* :func:`resolve_rm_upstream` listed for media source *ms*."""
    for directory, names in _deletions(ms, files):
        delete_files(album_dir / directory, list(names))


def plan_rm_upstream_all(
    album_dir: Path,
    media_sources: list[MediaSource],
    *,
    force: bool,
) -> tuple[RmUpstreamResult, ...]:
    """
    Return the files rm-upstream deletes from each of *media_sources*, deleting none.

    Images: deletions detected from {name}-jpg or {name}-img are
    propagated to {name}-jpg, {name}-img, edit-img, and orig-img.

    Videos: files missing from {name}-vid (relative to orig-vid) are
    removed from edit-vid and orig-vid.

    Every source is planned before any file is resolved, so one refusal
    (:class:`RmUpstreamRefusedError`) stops the whole album; it is what a
    dry run reports. See the module docstring for when a directory is
    ignored as a signal and when the operation is refused.
    """
    plans = [plan_rm_upstream(album_dir, ms, force=force) for ms in media_sources]
    check_rm_upstream_plans(plans, force=force)
    return tuple(resolve_rm_upstream(album_dir, plan) for plan in plans)


def rm_upstream(
    album_dir: Path,
    media_sources: list[MediaSource],
    *,
    force: bool,
) -> tuple[RmUpstreamResult, ...]:
    """
    Propagate the deletions in *media_sources*' browsable dirs to their archives.

    Deletes what :func:`plan_rm_upstream_all` finds, once it has found it for
    every source, so a refusal leaves the whole album untouched.
    """
    resolved = plan_rm_upstream_all(album_dir, media_sources, force=force)
    for ms, files in zip(media_sources, resolved, strict=True):
        apply_rm_upstream(album_dir, ms, files)
    return resolved
