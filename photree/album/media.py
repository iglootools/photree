"""
Move and remove media files across album media source directories.

Given relative file paths (as reported by ``album check``), resolves all
associated variants by key (image number for iOS, filename stem for std)
and moves or deletes them. A move carries the media IDs of the moved keys
along, so collections that reference them still resolve.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum, auto
from functools import partial
from pathlib import Path

from photree.album.store.file_matching import find_files_by_key
from photree.album.store.media_metadata import (
    MediaMetadata,
    MediaSourceMediaMetadata,
    load_media_metadata,
    save_media_metadata,
)
from photree.album.store.media_source import MediaKey, MediaSource, MediaSourceName
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.common import filechanges
from photree.common.filechanges import (
    delete_files,
    delete_path,
    make_dirs,
    remove_empty_dir,
)
from photree.common.kebab import kebab
from photree.foundation.ids import MediaId

# Moves one file from its first path to its second, like filechanges.move_file.
type MoveFileFn = Callable[[Path, Path], object]

type KeysByKind = dict[tuple[MediaSourceName, bool], frozenset[MediaKey]]
"""Media keys by media source name and kind (whether they are videos)."""

# A media file sits in a directory: at least the directory and the file name.
_MIN_PATH_PARTS = 2


@dataclass(frozen=True)
class MediaOpResult:
    """The files a media operation moved or removed, as ``(subdir, files)`` pairs."""

    files_by_dir: tuple[tuple[str, tuple[str, ...]], ...]

    @property
    def total(self) -> int:
        """Return the number of files moved or removed."""
        return sum(len(files) for _, files in self.files_by_dir)


class MediaOpErrorKind(StrEnum):
    """Why a move/remove request was refused before touching any file."""

    NO_MEDIA_SOURCES = auto()
    PATH_WITHOUT_DIRECTORY = auto()
    UNKNOWN_DIRECTORY = auto()
    MOVE_CONFLICT = auto()
    MEDIA_SOURCE_TYPE_MISMATCH = auto()
    NO_MATCHING_FILE = auto()


class MediaOpError(ValueError):
    """
    A media operation that cannot run.

    Carries structured fields; the CLI renders them with display paths.
    ``ValueError`` subclass for callers that already catch that.
    """

    def __init__(
        self,
        kind: MediaOpErrorKind,
        *,
        album_dir: Path,
        rel_path: str | None = None,
        rel_paths: tuple[str, ...] = (),
        subdir: str | None = None,
        conflicts: tuple[str, ...] = (),
        media_sources: tuple[MediaSourceName, ...] = (),
    ) -> None:
        """Build the error from its *kind*, the album and the fields it reports."""
        self.kind = kind
        self.album_dir = album_dir
        self.rel_path = rel_path
        self.rel_paths = rel_paths
        self.subdir = subdir
        self.conflicts = conflicts
        self.media_sources = media_sources
        super().__init__(f"{kebab(kind)}: {album_dir.name}")


def _build_dir_to_media_source(
    media_sources: list[MediaSource],
) -> dict[str, MediaSource]:
    return {d: ms for ms in media_sources for d in ms.all_subdirs}


def _find_matching_files(
    album_dir: Path,
    subdir: str,
    keys: set[MediaKey],
    ms: MediaSource,
) -> list[str]:
    directory = album_dir / subdir
    if not directory.is_dir():
        return []
    return find_files_by_key(keys, directory, ms.key_fn)


def find_variant_files(
    album_dir: Path,
    ms: MediaSource,
    keys: set[MediaKey],
    *,
    is_video: bool,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """
    Return ``(subdir, files)`` for every variant of the *keys* of *ms*.

    *is_video* says which of the source's media the keys name: an image and a
    video may share one. Sidecars and a Live Photo's video come with the image.
    """
    return tuple(
        (subdir, tuple(files))
        for subdir in (ms.video_variant_dirs if is_video else ms.image_variant_dirs)
        if (files := _find_matching_files(album_dir, subdir, keys, ms))
    )


@dataclass(frozen=True)
class _Target:
    """One requested file, located: its media source, kind, and key."""

    ms: MediaSource
    is_video: bool
    key: MediaKey


def _locate(
    album_dir: Path,
    rel_path: str,
    dir_to_ms: dict[str, MediaSource],
) -> _Target:
    """
    Locate a file in its media source.

    Handles both flat (``main-jpg/file``) and nested
    (``ios-main/orig-img/file``) directories. The directory, not the file's
    extension, says whether the media is an image or a video: a Live Photo's
    ``.MOV`` sits in the image directories beside its still and belongs to
    that image.
    """
    parts = Path(rel_path).parts
    if len(parts) < _MIN_PATH_PARTS:
        raise MediaOpError(
            MediaOpErrorKind.PATH_WITHOUT_DIRECTORY,
            album_dir=album_dir,
            rel_path=rel_path,
        )
    subdir = str(Path(*parts[:-1]))
    ms = dir_to_ms.get(subdir)
    if ms is None:
        raise MediaOpError(
            MediaOpErrorKind.UNKNOWN_DIRECTORY,
            album_dir=album_dir,
            subdir=subdir,
        )
    filename = parts[-1]
    return _Target(
        ms=ms,
        is_video=subdir in ms.video_variant_dirs,
        key=ms.key_fn(filename),
    )


@dataclass(frozen=True)
class _MediaGroup:
    """The requested media of one media source and kind, with their variant files."""

    ms: MediaSource
    is_video: bool
    variants: tuple[tuple[str, tuple[str, ...]], ...]


def _resolve_groups(album_dir: Path, relative_paths: list[str]) -> list[_MediaGroup]:
    media_sources = discover_media_sources(album_dir)
    if not media_sources:
        raise MediaOpError(MediaOpErrorKind.NO_MEDIA_SOURCES, album_dir=album_dir)

    dir_to_ms = _build_dir_to_media_source(media_sources)
    targets = [_locate(album_dir, rel_path, dir_to_ms) for rel_path in relative_paths]
    # Group keys by (media source, image-or-video); dict.fromkeys keeps the
    # first-seen order of the groups.
    groups = dict.fromkeys((t.ms, t.is_video) for t in targets)

    resolved = [
        _MediaGroup(
            ms=ms,
            is_video=video,
            variants=find_variant_files(
                album_dir,
                ms,
                {t.key for t in targets if t.ms == ms and t.is_video == video},
                is_video=video,
            ),
        )
        for ms, video in groups
    ]
    _require_every_path_matched(album_dir, relative_paths, targets, resolved)
    return resolved


def _require_every_path_matched(
    album_dir: Path,
    relative_paths: list[str],
    targets: list[_Target],
    groups: list[_MediaGroup],
) -> None:
    """Raise ``NO_MATCHING_FILE`` with every path whose key matches no file."""
    found = {
        (g.ms, g.is_video, g.ms.key_fn(f))
        for g in groups
        for _, files in g.variants
        for f in files
    }
    unmatched = tuple(
        rel_path
        for rel_path, t in zip(relative_paths, targets, strict=True)
        if (t.ms, t.is_video, t.key) not in found
    )
    if unmatched:
        raise MediaOpError(
            MediaOpErrorKind.NO_MATCHING_FILE,
            album_dir=album_dir,
            rel_paths=unmatched,
        )


def _variants_of(groups: list[_MediaGroup]) -> list[tuple[str, list[str]]]:
    return [(subdir, list(files)) for g in groups for subdir, files in g.variants]


def resolve_variants(
    album_dir: Path,
    relative_paths: list[str],
) -> list[tuple[str, list[str]]]:
    """
    Return ``[(subdir, [filename, ...])]`` with every variant file of the paths.

    Searches across the media source directory structure.

    Raises :class:`MediaOpError` when a path cannot be mapped to a media
    source, or names a file that matches nothing (``NO_MATCHING_FILE``, with
    every such path).
    """
    return _variants_of(_resolve_groups(album_dir, relative_paths))


def _rmdir_if_empty(directory: Path) -> bool:
    """Remove *directory* when it exists and is empty; return whether it did."""
    is_empty = directory.is_dir() and not any(directory.iterdir())
    if is_empty:
        remove_empty_dir(directory)
    return is_empty


def remove_empty_dirs(album_dir: Path, subdirs: Iterable[str]) -> None:
    """Remove each emptied subdir, and the archive dir holding it once empty too."""
    for directory in (album_dir / subdir for subdir in subdirs):
        if _rmdir_if_empty(directory) and directory.parent != album_dir:
            _rmdir_if_empty(directory.parent)


def _check_move_conflicts(
    variants: list[tuple[str, list[str]]],
    dest_album: Path,
    dest_dir_to_ms: dict[str, MediaSource],
) -> list[str]:
    """Return a sorted list of conflicting file paths, empty if no conflicts."""
    return sorted(
        {
            f"{subdir}/{existing}"
            for subdir, files in variants
            if (ms := dest_dir_to_ms.get(subdir)) is not None
            for existing in _find_matching_files(
                dest_album,
                subdir,
                {ms.key_fn(f) for f in files},
                ms,
            )
        },
    )


def _find_media_source_type_mismatches(
    groups: list[_MediaGroup],
    dest_media_sources: list[MediaSource],
) -> tuple[MediaSourceName, ...]:
    """Return the moved media sources' names the destination has with the other type."""
    dest_types = {ms.name: ms.media_source_type for ms in dest_media_sources}
    return tuple(
        sorted(
            {
                g.ms.name
                for g in groups
                if dest_types.get(g.ms.name, g.ms.media_source_type)
                != g.ms.media_source_type
            },
        ),
    )


def _validate_move(groups: list[_MediaGroup], dest_album: Path) -> None:
    dest_media_sources = discover_media_sources(dest_album)
    mismatches = _find_media_source_type_mismatches(groups, dest_media_sources)
    if mismatches:
        raise MediaOpError(
            MediaOpErrorKind.MEDIA_SOURCE_TYPE_MISMATCH,
            album_dir=dest_album,
            media_sources=mismatches,
        )

    conflicts = _check_move_conflicts(
        _variants_of(groups),
        dest_album,
        _build_dir_to_media_source(dest_media_sources),
    )
    if conflicts:
        raise MediaOpError(
            MediaOpErrorKind.MOVE_CONFLICT,
            album_dir=dest_album,
            conflicts=tuple(conflicts),
        )


def _moved_keys(
    groups: list[_MediaGroup],
) -> KeysByKind:
    return {
        (g.ms.name, g.is_video): frozenset(
            g.ms.key_fn(f) for _, files in g.variants for f in files
        )
        for g in groups
    }


def _without_keys(
    ids: dict[MediaId, MediaKey],
    keys: frozenset[MediaKey],
) -> dict[MediaId, MediaKey]:
    return {uuid: key for uuid, key in ids.items() if key not in keys}


def _with_keys(
    ids: dict[MediaId, MediaKey],
    keys: frozenset[MediaKey],
) -> dict[MediaId, MediaKey]:
    return {uuid: key for uuid, key in ids.items() if key in keys}


def _transfer_ids(
    source_ms: MediaSourceMediaMetadata,
    dest_ms: MediaSourceMediaMetadata,
    image_keys: frozenset[MediaKey],
    video_keys: frozenset[MediaKey],
) -> tuple[MediaSourceMediaMetadata, MediaSourceMediaMetadata]:
    return (
        MediaSourceMediaMetadata(
            images=_without_keys(source_ms.images, image_keys),
            videos=_without_keys(source_ms.videos, video_keys),
        ),
        MediaSourceMediaMetadata(
            images={
                **_without_keys(dest_ms.images, image_keys),
                **_with_keys(source_ms.images, image_keys),
            },
            videos={
                **_without_keys(dest_ms.videos, video_keys),
                **_with_keys(source_ms.videos, video_keys),
            },
        ),
    )


def compute_media_id_transfer(
    source: MediaMetadata,
    dest: MediaMetadata,
    moved_keys: KeysByKind,
) -> tuple[MediaMetadata, MediaMetadata]:
    """
    Return the source's and destination's media IDs after a move.

    *moved_keys* holds the keys moved, by ``(media source name, is_video)``.
    Each moved key's UUID leaves the source and joins the same media source
    and kind in the destination. A destination entry for a moved key is
    dropped: no file with that key was there (the move refuses conflicts), so
    the entry was stale, and keeping it would give the moved media two IDs.
    """
    empty = MediaSourceMediaMetadata()
    transfers = {
        name: _transfer_ids(
            source.media_sources.get(name, empty),
            dest.media_sources.get(name, empty),
            moved_keys.get((name, False), frozenset()),
            moved_keys.get((name, True), frozenset()),
        )
        for name in sorted({name for name, _ in moved_keys})
    }
    return (
        MediaMetadata(
            media_sources={
                **source.media_sources,
                **{
                    n: s for n, (s, _) in transfers.items() if n in source.media_sources
                },
            },
        ),
        MediaMetadata(
            media_sources={
                **dest.media_sources,
                **{
                    n: d
                    for n, (_, d) in transfers.items()
                    if n in dest.media_sources or d.images or d.videos
                },
            },
        ),
    )


@dataclass(frozen=True)
class MediaMovePlan:
    """
    The media files a move takes to another album, resolved before any moves.

    *source_ids* and *dest_ids* are the albums' media IDs as read before the
    move, which it transfers once every file is in the destination.
    """

    source_album: Path
    dest_album: Path
    files_by_dir: tuple[tuple[str, tuple[str, ...]], ...]
    moved_keys: KeysByKind
    source_ids: MediaMetadata | None
    dest_ids: MediaMetadata | None

    def result(self) -> MediaOpResult:
        """Return the files the move takes."""
        return MediaOpResult(files_by_dir=self.files_by_dir)


def plan_media_move(
    source_album: Path,
    dest_album: Path,
    relative_paths: list[str],
) -> MediaMovePlan:
    """
    Resolve the media files to move and all their variants, moving nothing.

    Raises :class:`MediaOpError`:

    - ``NO_MATCHING_FILE``, with the paths, when a path matches no file.
    - ``MEDIA_SOURCE_TYPE_MISMATCH``, with the media source names, when the
      destination has a media source of the same name but the other type
      (iOS or std): moving would put an ``ios-<name>/`` and a
      ``std-<name>/`` archive side by side, which every derived-data command
      then refuses.
    - ``MOVE_CONFLICT``, with the conflicting paths, when the destination
      already holds files with the same key.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when
    either album's media IDs cannot be read: moving without them would let
    the next refresh mint new IDs.
    """
    groups = _resolve_groups(source_album, relative_paths)
    _validate_move(groups, dest_album)
    return MediaMovePlan(
        source_album=source_album,
        dest_album=dest_album,
        files_by_dir=_files_by_dir(_variants_of(groups)),
        moved_keys=_moved_keys(groups),
        source_ids=load_media_metadata(source_album),
        dest_ids=load_media_metadata(dest_album),
    )


def carry_out_media_move(
    plan: MediaMovePlan,
    *,
    move_file: MoveFileFn = filechanges.move_file,
) -> MediaOpResult:
    """
    Move the files of *plan*, then transfer their media IDs.

    All or nothing: when a move fails or is interrupted (a full disk, Ctrl-C),
    the files already moved go back to the source album, so no media is left
    split between the two. The media IDs are written only once every file is
    in the destination. *move_file* moves one file (by default
    :func:`~photree.common.filechanges.move_file`, across filesystems too).
    """
    variants = [(subdir, list(files)) for subdir, files in plan.files_by_dir]
    _move_all_or_nothing(
        plan.source_album,
        plan.dest_album,
        variants,
        move_file=move_file,
        then=partial(
            _save_transferred_media_ids,
            plan.source_album,
            plan.dest_album,
            plan.source_ids,
            plan.dest_ids,
            plan.moved_keys,
        ),
    )
    remove_empty_dirs(plan.source_album, [subdir for subdir, _ in variants])
    return plan.result()


def move_media(
    source_album: Path,
    dest_album: Path,
    relative_paths: list[str],
    *,
    move_file: MoveFileFn = filechanges.move_file,
) -> MediaOpResult:
    """
    Move media files and all their variants to another media source.

    Plans the move (:func:`plan_media_move`, which raises every refusal
    before anything moves), then carries it out (:func:`carry_out_media_move`).
    """
    return carry_out_media_move(
        plan_media_move(source_album, dest_album, relative_paths),
        move_file=move_file,
    )


def _move_all_or_nothing(
    source_album: Path,
    dest_album: Path,
    variants: list[tuple[str, list[str]]],
    *,
    move_file: MoveFileFn,
    then: Callable[[], None],
) -> None:
    """
    Move the *variants* to *dest_album*, then run *then*; undo it all on failure.

    The caller's conflict check guarantees no destination file existed
    before, so the filesystem alone says what to undo (see
    :func:`_undo_moves`).
    """
    moves = [
        (source_album / subdir / f, dest_album / subdir / f)
        for subdir, files in variants
        for f in files
    ]
    try:
        for src, dst in moves:
            make_dirs(dst.parent)
            move_file(src, dst)
        then()
    except BaseException:
        _undo_moves(moves, move_file=move_file)
        remove_empty_dirs(dest_album, [subdir for subdir, _ in variants])
        raise


def _undo_moves(moves: list[tuple[Path, Path]], *, move_file: MoveFileFn) -> None:
    """
    Put every moved file back, and drop a copy a cross-filesystem move left.

    A *dst* without its *src* was moved and goes back; a *dst* beside its
    *src* is the partial copy of a move interrupted before it deleted the
    source.
    """
    for src, dst in reversed(moves):
        match (src.exists(), dst.exists()):
            case (False, True):
                move_file(dst, src)
            case (True, True):
                delete_path(dst)
            case _:
                pass


def _save_transferred_media_ids(
    source_album: Path,
    dest_album: Path,
    source_ids: MediaMetadata | None,
    dest_ids: MediaMetadata | None,
    moved_keys: KeysByKind,
) -> None:
    """Write the media IDs after the move, leaving untouched any that did not change."""
    source_before = source_ids or MediaMetadata()
    dest_before = dest_ids or MediaMetadata()
    source_after, dest_after = compute_media_id_transfer(
        source_before,
        dest_before,
        moved_keys,
    )
    # Destination first: a run killed between the two writes leaves the moved
    # IDs in both albums, which the source's next refresh drops as stale,
    # rather than in neither.
    if dest_after != dest_before:
        save_media_metadata(dest_album, dest_after)
    if source_after != source_before:
        save_media_metadata(source_album, source_after)


@dataclass(frozen=True)
class MediaRemovalPlan:
    """The media files a removal deletes, every variant included."""

    album_dir: Path
    files_by_dir: tuple[tuple[str, tuple[str, ...]], ...]

    def result(self) -> MediaOpResult:
        """Return the files the removal deletes."""
        return MediaOpResult(files_by_dir=self.files_by_dir)


def plan_media_removal(album_dir: Path, relative_paths: list[str]) -> MediaRemovalPlan:
    """
    Resolve the files at *relative_paths* and every variant of them, deleting nothing.

    Raises :class:`MediaOpError` when a path cannot be mapped to a media
    source or matches no file.
    """
    return MediaRemovalPlan(
        album_dir=album_dir,
        files_by_dir=_files_by_dir(resolve_variants(album_dir, relative_paths)),
    )


def carry_out_media_removal(plan: MediaRemovalPlan) -> MediaOpResult:
    """Delete the files of *plan*, and the directories that leaves empty."""
    for subdir, files in plan.files_by_dir:
        delete_files(plan.album_dir / subdir, list(files))
    remove_empty_dirs(plan.album_dir, [subdir for subdir, _ in plan.files_by_dir])
    return plan.result()


def rm_media(album_dir: Path, relative_paths: list[str]) -> MediaOpResult:
    """
    Delete the files at *relative_paths* and every variant of them.

    Directories left empty are removed too. Raises :class:`MediaOpError`,
    before deleting anything, when a path cannot be mapped to a media source
    or matches no file.
    """
    return carry_out_media_removal(plan_media_removal(album_dir, relative_paths))


def _files_by_dir(
    variants: list[tuple[str, list[str]]],
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    return tuple((subdir, tuple(files)) for subdir, files in variants)
