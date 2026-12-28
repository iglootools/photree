"""
Merge several albums into the first of them.

It keeps its ID, series, title, location and tag, and takes the date covering
them all. The others are deleted once their files and media IDs have moved.

:func:`plan_album_merge` decides, :func:`carry_out_album_merge` moves the files.
"""

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import reduce
from pathlib import Path

from photree.album.media import compute_media_id_transfer
from photree.album.naming import ParsedAlbumName, reconstruct_name
from photree.album.regroup.rules import (
    NamedAlbum,
    NamedPeer,
    RegroupError,
    RegroupErrorKind,
    find_other_albums,
    load_named_album,
    require_free_target,
    require_valid_name,
    sibling_album_dir,
)
from photree.album.store.curated import read_curated_files
from photree.album.store.media_metadata import (
    MediaMetadata,
    load_media_metadata,
    save_media_metadata,
)
from photree.album.store.media_source import MediaSource, MediaSourceName
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.needs_rebuild import mark_for_rebuild, needs_rebuild
from photree.common.filechanges import delete_path, make_dirs, move_files, rename_path
from photree.common.fs import file_ext, is_system_file, list_files
from photree.dates import compute_covering_date, is_day_precision
from photree.foundation.commandlog import DISCARDED_DIR
from photree.foundation.ids import AlbumId
from photree.foundation.layout import PHOTREE_DIR


@dataclass(frozen=True)
class MergedAlbum:
    """An album that goes into another, with the files it brings."""

    album_dir: Path
    album_id: AlbumId
    files: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class AlbumMergePlan:
    """
    What a merge does: move the files of *merged* to *album_dir*, renamed *target*.

    *media_ids* are the media IDs it ends up with, ``None`` when no album has
    any. *to_rebuild* are the browsable directories it cannot trust.
    """

    album_dir: Path
    album_id: AlbumId
    target: Path
    merged: tuple[MergedAlbum, ...]
    media_ids: MediaMetadata | None
    to_rebuild: tuple[str, ...]


def compute_merged_name(
    names: Sequence[ParsedAlbumName],
    peers: Sequence[NamedPeer],
) -> ParsedAlbumName:
    """
    Return the name of the album merging *names* into the first.

    Its date covers them all. A day's album keeps a part number, the lowest of
    them, only while other *peers* of that day are there to tell apart.
    """
    first = names[0]
    covering = compute_covering_date([n.date for n in names])
    parts = [n.part for n in names if n.part is not None]
    needs_part = is_day_precision(covering) and any(
        peer.name.date == covering
        and (peer.name.private == first.private or peer.name.part is not None)
        for peer in peers
    )
    return replace(
        first,
        date=covering,
        part=min(parts) if parts and needs_part else None,
    )


@dataclass(frozen=True)
class _Contents:
    """An album to merge, with its media sources and their files."""

    album: NamedAlbum
    sources: tuple[MediaSource, ...]
    files: tuple[tuple[str, tuple[str, ...]], ...]

    @property
    def path(self) -> Path:
        return self.album.path


def _read_contents(album: NamedAlbum) -> _Contents:
    sources = tuple(discover_media_sources(album.path))
    return _Contents(
        album,
        sources,
        tuple(
            (subdir, tuple(files))
            for ms in sources
            for subdir in ms.all_subdirs
            if (files := list_files(album.path / subdir))
        ),
    )


def plan_album_merge(
    album_dirs: Sequence[Path],
    *,
    gallery_of: Callable[[Path], Path | None] = lambda _: None,
) -> AlbumMergePlan:
    """
    Decide how to merge *album_dirs*, two or more, into the first.

    Changes nothing. *gallery_of* gives the gallery an album is in, if any.
    Raises :class:`RegroupError` when they cannot be merged without losing or
    mixing something.
    """
    albums = [load_named_album(d) for d in album_dirs]
    first = albums[0]
    paths = [a.path for a in albums]
    duplicate = next((p for p in paths if paths.count(p) > 1), None)
    if duplicate is not None:
        raise RegroupError(RegroupErrorKind.DUPLICATE_ALBUM, duplicate)
    _require_same(
        albums,
        lambda a: gallery_of(a.path),
        RegroupErrorKind.DIFFERENT_GALLERIES,
    )
    _require_same(albums, lambda a: a.name.private, RegroupErrorKind.MIXED_PRIVACY)

    contents = [_read_contents(a) for a in albums]
    _require_mergeable(contents)
    name = compute_merged_name(
        [a.name for a in albums],
        find_other_albums(paths, gallery_of(first.path)),
    )
    target = sibling_album_dir(first.path, reconstruct_name(name))
    if target in paths[1:]:
        # Free by the time of the rename: this merge deletes the album there.
        require_valid_name(target)
    else:
        require_free_target(target, first.path)
    return AlbumMergePlan(
        album_dir=first.path,
        album_id=first.album_id,
        target=target,
        merged=tuple(
            MergedAlbum(c.path, c.album.album_id, c.files) for c in contents[1:]
        ),
        media_ids=_merge_media_ids(contents),
        to_rebuild=_dirs_to_rebuild(contents),
    )


def _require_same(
    albums: Sequence[NamedAlbum],
    value_of: Callable[[NamedAlbum], object],
    kind: RegroupErrorKind,
) -> None:
    """Raise *kind* on the first album whose value is not the first one's."""
    expected = value_of(albums[0])
    for album in albums[1:]:
        if value_of(album) != expected:
            raise RegroupError(kind, album.path, names=(albums[0].path.name,))


def _require_mergeable(contents: Sequence[_Contents]) -> None:
    """Raise when merging would lose files, overwrite some or mix two archives."""
    first = contents[0].path
    curated_files = read_curated_files(first)
    types = {(ms.name, ms.media_source_type) for c in contents for ms in c.sources}
    names = [name for name, _ in types]
    problems = (
        (
            RegroupErrorKind.MEDIA_SOURCE_TYPE_MISMATCH,
            sorted({n for n in names if names.count(n) > 1}),
        ),
        (
            RegroupErrorKind.EXTRA_FILES,
            [
                f"{c.path.name}/{extra}"
                for c in contents[1:]
                for extra in _extras(c, curated_files)
            ],
        ),
        (RegroupErrorKind.MEDIA_CONFLICT, _find_conflicts(contents)),
    )
    for kind, found in problems:
        if found:
            raise RegroupError(kind, first, names=tuple(found))


def _extras(contents: _Contents, curated_files: Mapping[Path, bytes]) -> list[str]:
    """
    Return what the album holds that a merge would lose, relative to it.

    A curated file is lost unless *curated_files*, those of the album that
    stays, hold the same one, as they do after a split.
    """
    root = contents.path
    subdirs = {subdir for ms in contents.sources for subdir in ms.all_subdirs}
    parents = {ms.archive_dir for ms in contents.sources}
    moved = {f"{subdir}/{f}" for subdir, files in contents.files for f in files}
    known = {PHOTREE_DIR, *subdirs, *parents, *moved}

    def walk(directory: Path) -> Iterator[str]:
        for entry in sorted(directory.iterdir()):
            relative = str(entry.relative_to(root))
            if relative not in known and not is_system_file(entry.name):
                yield relative
            elif relative in subdirs or relative in parents:
                yield from walk(entry)

    # What a discarded command kept may be the only copy of a photo.
    discarded = Path(PHOTREE_DIR) / DISCARDED_DIR
    return [
        *walk(root),
        *([str(discarded)] if (root / discarded).exists() else []),
        *(
            str(path)
            for path, content in read_curated_files(root).items()
            if curated_files.get(path) != content
        ),
    ]


def _identities(contents: _Contents) -> Iterator[tuple[tuple[object, ...], str]]:
    """
    Yield what each file of the album is known by, with its path.

    Its path, and the key of its media item: two albums may hold one item under
    two names. Case is ignored, as the macOS filesystem does.
    """
    by_subdir = {
        subdir: (ms, subdir in ms.video_variant_dirs)
        for ms in contents.sources
        for subdir in ms.all_subdirs
    }
    for subdir, files in contents.files:
        ms, is_video = by_subdir[subdir]
        for name in files:
            path = f"{subdir}/{name}"
            yield (path.casefold(),), path
            if file_ext(name) in ms.media_extensions and (key := ms.key_fn(name)):
                yield (ms.name, is_video, key.casefold()), path


def _find_conflicts(contents: Sequence[_Contents]) -> list[str]:
    """Return the files of an album that one listed before it holds already."""
    owners: dict[tuple[object, ...], Path] = {}
    # A loop: each file is looked up in what the albums before it hold.
    found: dict[str, None] = {}
    for c in contents:
        for identity, path in _identities(c):
            if owners.setdefault(identity, c.path) != c.path:
                found[f"{c.path.name}/{path}"] = None
    return list(found)


def _merge_media_ids(contents: Sequence[_Contents]) -> MediaMetadata | None:
    loaded = [load_media_metadata(c.path) for c in contents]
    if all(ids is None for ids in loaded):
        return None
    return reduce(
        lambda dest, source: compute_media_id_transfer(
            source[1] or MediaMetadata(),
            dest,
            _keys_of(source[0]),
        )[1],
        zip(contents[1:], loaded[1:], strict=True),
        loaded[0] or MediaMetadata(),
    )


def _keys_of(contents: _Contents) -> dict[tuple[MediaSourceName, bool], frozenset[str]]:
    """Return the keys of the album's original media, by source and kind."""
    files = dict(contents.files)
    return {
        (ms.name, is_video): frozenset(
            ms.key_fn(f) for f in files.get(subdir, ()) if file_ext(f) in extensions
        )
        for ms in contents.sources
        for is_video, subdir, extensions in (
            (False, ms.orig_img_dir, ms.img_extensions),
            (True, ms.orig_vid_dir, ms.vid_extensions),
        )
    }


def _dirs_to_rebuild(contents: Sequence[_Contents]) -> tuple[str, ...]:
    """
    Return the browsable directories the merged album cannot trust.

    One that an album has to rebuild, or that is empty in one album and not in
    another: the media it lacks would read as deleted by the user, and
    ``fix --rm-upstream`` would delete their originals.
    """
    states: dict[str, list[tuple[bool, bool]]] = {}
    for c in contents:
        files = dict(c.files)
        for ms in c.sources:
            for original, derived in (
                (ms.orig_img_dir, ms.img_dir),
                (ms.orig_img_dir, ms.jpg_dir),
                (ms.orig_vid_dir, ms.vid_dir),
            ):
                if original in files:
                    states.setdefault(derived, []).append(
                        (derived in files, needs_rebuild(c.path, derived)),
                    )
    return tuple(
        subdir
        for subdir, found in sorted(states.items())
        if any(marked for _, marked in found) or len({full for full, _ in found}) > 1
    )


def carry_out_album_merge(plan: AlbumMergePlan) -> None:
    """
    Move the files of the merged albums, delete those albums, then rename the first.

    A failure raises, leaving the command log to undo what was done.
    """
    for album in plan.merged:
        for subdir, files in album.files:
            move_files(album.album_dir / subdir, plan.album_dir / subdir, list(files))
    if plan.media_ids is not None:
        save_media_metadata(plan.album_dir, plan.media_ids)
    for subdir in plan.to_rebuild:
        mark_for_rebuild(plan.album_dir, subdir)
    for album in plan.merged:
        delete_path(album.album_dir)
    if plan.target != plan.album_dir:
        make_dirs(plan.target.parent)
        rename_path(plan.album_dir, plan.target)
