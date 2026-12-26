"""
Render a browsable directory structure with symlinks.

Creates ``<gallery-dir>/browsable/`` with a hierarchy of symlinks
organized by visibility (public/private), type (albums/collections),
and grouping (by-year, all-time).

Called by ``gallery refresh`` after album and collection refresh.
"""

import errno
import os
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from functools import partial
from itertools import groupby
from operator import attrgetter, itemgetter
from pathlib import Path

from photree.album.naming import parse_album_name
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.media_metadata import load_media_metadata
from photree.album.store.media_source import MediaSource
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.metadata import load_album_metadata
from photree.collection.naming import parse_collection_name, parse_collection_year
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import CollectionMetadata
from photree.common.batch import run_until_failure
from photree.common.filechanges import derived_change
from photree.common.replacement import replace_dir
from photree.foundation.layout import BROWSABLE_DIR, COLLECTIONS_DIR
from photree.foundation.metadata_io import read_or_none
from photree.foundation.staging import StagingKind, prune_staging_dir, staging_dir


class BrowsableRefreshErrorKind(StrEnum):
    """Why the browsable tree could not be (fully) rendered."""

    REGULAR_FILE = auto()
    """``path``: a regular file inside ``browsable/`` (only links expected)."""

    ALBUM_MISSING_METADATA = auto()
    """``path``: album whose ``album.yaml`` cannot be read."""

    ALBUM_UNPARSEABLE_NAME = auto()
    """``path``: album whose name has no parseable date."""

    DUPLICATE_ALBUM_ID = auto()
    """``album_id``: an ID several albums share; ``albums``: those albums."""

    COLLECTION_UNREADABLE_METADATA = auto()
    """``path``: collection whose ``collection.yaml`` cannot be read."""

    DUPLICATE_COLLECTION_ID = auto()
    """``collection_id``: an ID several collections share; ``collections``: those."""

    CYCLE = auto()
    """``path``: collection reached again through its own members."""

    LINK_COLLISION = auto()
    """``path``: link that two different ``targets`` would both claim."""

    FILESYSTEM_ERROR = auto()
    """``path``: what a failed write named, ``cause`` its error; the tree is partial."""


@dataclass(frozen=True)
class BrowsableRefreshError:
    """A problem that stopped part of the browsable tree from being rendered."""

    kind: BrowsableRefreshErrorKind
    path: Path
    collection_id: str | None = None
    targets: tuple[Path, ...] = ()
    album_id: str | None = None
    albums: tuple[Path, ...] = ()
    collections: tuple[Path, ...] = ()
    cause: OSError | None = None


class DanglingMemberKind(StrEnum):
    """Which member list of a collection references an unknown ID."""

    ALBUM = auto()
    COLLECTION = auto()
    IMAGE = auto()
    VIDEO = auto()


@dataclass(frozen=True)
class DanglingMember:
    """
    A collection member ID that resolves to nothing in the gallery.

    Rendering skips it, so it is reported rather than failing the refresh:
    the browsable tree is a derived view and the rest of it is still valid.
    """

    collection_path: Path
    kind: DanglingMemberKind
    member_id: str


@dataclass(frozen=True)
class BrowsableRefreshResult:
    """What the browsable refresh rendered, and the errors and dangling members."""

    albums_rendered: int = 0
    collections_rendered: int = 0
    symlinks_created: int = 0
    errors: tuple[BrowsableRefreshError, ...] = ()
    dangling_members: tuple[DanglingMember, ...] = ()

    @property
    def success(self) -> bool:
        """Whether the refresh hit no error; dangling members do not count."""
        return len(self.errors) == 0


def _validate_browsable_dir(browsable_dir: Path) -> BrowsableRefreshError | None:
    """
    Validate that browsable/ only contains directories and symlinks.

    Returns an error naming the first regular file found, else ``None``.
    """
    regular_file = next(
        (
            path
            for path in (
                browsable_dir.rglob("*") if browsable_dir.exists() else iter(())
            )
            if path.is_file() and not path.is_symlink()
        ),
        None,
    )
    return (
        BrowsableRefreshError(BrowsableRefreshErrorKind.REGULAR_FILE, regular_file)
        if regular_file is not None
        else None
    )


@dataclass(frozen=True)
class _AlbumEntry:
    """Album info needed for rendering."""

    path: Path
    album_id: str
    name: str
    private: bool
    year: str
    media_sources: tuple[MediaSource, ...]


@dataclass(frozen=True)
class _CollectionEntry:
    """Collection info needed for rendering."""

    path: Path
    collection_id: str
    name: str
    private: bool
    year: str | None
    album_ids: tuple[str, ...]
    collection_ids: tuple[str, ...]
    image_ids: tuple[str, ...]
    video_ids: tuple[str, ...]


@dataclass(frozen=True)
class _MediaLocation:
    """Where a media item's browsable files live."""

    album_path: Path
    private: bool
    media_source: MediaSource
    key: str


type _DirPicker = Callable[[MediaSource], str]


def _image_dir(ms: MediaSource) -> str:
    return ms.jpg_dir


def _video_dir(ms: MediaSource) -> str:
    return ms.vid_dir


def _try_scan_album(album_dir: Path) -> _AlbumEntry | BrowsableRefreshError:
    """Scan a single album. Returns its entry or why it cannot be rendered."""
    meta = read_or_none(load_album_metadata, album_dir)
    parsed = parse_album_name(album_dir.name)
    if meta is None:
        return BrowsableRefreshError(
            BrowsableRefreshErrorKind.ALBUM_MISSING_METADATA,
            album_dir,
        )
    if parsed is None:
        return BrowsableRefreshError(
            BrowsableRefreshErrorKind.ALBUM_UNPARSEABLE_NAME,
            album_dir,
        )
    return _AlbumEntry(
        path=album_dir,
        album_id=meta.id,
        name=album_dir.name,
        private=parsed.private,
        # Every date format starts with YYYY.
        year=parsed.date[:4],
        media_sources=tuple(discover_media_sources(album_dir)),
    )


def _build_media_locations(album: _AlbumEntry) -> dict[str, _MediaLocation]:
    """Build media ID → browsable file location mappings for one album."""
    media_meta = load_media_metadata(album.path)
    ms_by_name = {ms.name: ms for ms in album.media_sources}
    return (
        {
            mid: _MediaLocation(
                album_path=album.path,
                private=album.private,
                media_source=ms,
                key=key,
            )
            for source_name, source in media_meta.media_sources.items()
            for ms in [ms_by_name.get(source_name)]
            if ms is not None
            for mid, key in [*source.images.items(), *source.videos.items()]
        }
        if media_meta is not None
        else {}
    )


def _scan_album_entries(
    gallery_dir: Path,
) -> tuple[
    dict[str, _AlbumEntry],
    dict[str, _MediaLocation],
    tuple[BrowsableRefreshError, ...],
]:
    """
    Scan albums and build album + media location lookups.

    Albums that share an ID (a copied album directory) are an error: only one
    of them could be rendered, and their media IDs would collide too.
    """
    results = [_try_scan_album(d) for d in discover_gallery_albums(gallery_dir)]
    entries = [r for r in results if isinstance(r, _AlbumEntry)]
    albums = {entry.album_id: entry for entry in entries}
    media_locations = {
        mid: loc
        for album in albums.values()
        for mid, loc in _build_media_locations(album).items()
    }
    errors = (
        *(r for r in results if isinstance(r, BrowsableRefreshError)),
        *_duplicate_id_errors(entries),
    )
    return albums, media_locations, errors


def _paths_by_shared_id(
    ids_and_paths: Iterable[tuple[str, Path]],
) -> dict[str, tuple[Path, ...]]:
    """
    Map each ID that several paths share to those paths, in the order given.

    IDs held by a single path are left out.
    """
    paths_by_id = {
        entity_id: tuple(path for _, path in group)
        for entity_id, group in groupby(
            sorted(ids_and_paths, key=itemgetter(0)),
            key=itemgetter(0),
        )
    }
    return {
        entity_id: paths for entity_id, paths in paths_by_id.items() if len(paths) > 1
    }


def _duplicate_id_errors(
    entries: list[_AlbumEntry],
) -> tuple[BrowsableRefreshError, ...]:
    """Return one error per album ID that several of *entries* share."""
    return tuple(
        BrowsableRefreshError(
            BrowsableRefreshErrorKind.DUPLICATE_ALBUM_ID,
            paths[0],
            album_id=album_id,
            albums=paths,
        )
        for album_id, paths in _paths_by_shared_id(
            (entry.album_id, entry.path) for entry in entries
        ).items()
    )


def _collection_entry(col_dir: Path, meta: CollectionMetadata) -> _CollectionEntry:
    return _CollectionEntry(
        path=col_dir,
        collection_id=meta.id,
        name=col_dir.name,
        private=parse_collection_name(col_dir.name).private,
        year=parse_collection_year(col_dir.name),
        album_ids=tuple(meta.albums),
        collection_ids=tuple(meta.collections),
        image_ids=tuple(meta.images),
        video_ids=tuple(meta.videos),
    )


def _scan_collection_entries(
    gallery_dir: Path,
) -> tuple[dict[str, _CollectionEntry], tuple[BrowsableRefreshError, ...]]:
    """
    Scan collections and index them by ID.

    Collections that share an ID (a copied collection directory) are an
    error, as albums sharing one are: only one of them could be rendered,
    and members referring to the ID would pick one arbitrarily.
    """
    loaded = [
        (col_dir, read_or_none(load_collection_metadata, col_dir))
        for col_dir in discover_collections(gallery_dir / COLLECTIONS_DIR)
    ]
    readable = [(col_dir, meta) for col_dir, meta in loaded if meta is not None]
    return (
        {meta.id: _collection_entry(col_dir, meta) for col_dir, meta in readable},
        (
            *(
                BrowsableRefreshError(
                    BrowsableRefreshErrorKind.COLLECTION_UNREADABLE_METADATA,
                    col_dir,
                )
                for col_dir, meta in loaded
                if meta is None
            ),
            *(
                BrowsableRefreshError(
                    BrowsableRefreshErrorKind.DUPLICATE_COLLECTION_ID,
                    paths[0],
                    collection_id=collection_id,
                    collections=paths,
                )
                for collection_id, paths in _paths_by_shared_id(
                    (meta.id, col_dir) for col_dir, meta in readable
                ).items()
            ),
        ),
    )


def _dangling_members(
    collections: Mapping[str, _CollectionEntry],
    albums: Mapping[str, _AlbumEntry],
    media_locations: Mapping[str, _MediaLocation],
) -> tuple[DanglingMember, ...]:
    """
    Member IDs of every collection that resolve to nothing.

    Computed once per collection (not per rendering, since a sub-collection
    renders once per parent) so each dangling ID is reported once.
    """
    member_lists: list[
        tuple[
            DanglingMemberKind,
            Callable[[_CollectionEntry], tuple[str, ...]],
            Mapping[str, object],
        ]
    ] = [
        (DanglingMemberKind.ALBUM, lambda c: c.album_ids, albums),
        (DanglingMemberKind.COLLECTION, lambda c: c.collection_ids, collections),
        (DanglingMemberKind.IMAGE, lambda c: c.image_ids, media_locations),
        (DanglingMemberKind.VIDEO, lambda c: c.video_ids, media_locations),
    ]
    return tuple(
        DanglingMember(collection_path=col.path, kind=kind, member_id=member_id)
        for col in collections.values()
        for kind, members, known in member_lists
        for member_id in members(col)
        if member_id not in known
    )


@dataclass(frozen=True)
class _Link:
    """A symlink to create: *link* pointing at *target*."""

    target: Path
    link: Path


def _make_relative_symlink(target: Path, link: Path, *, link_dir: Path) -> None:
    """Create a symlink at *link* to *target*, relative to *link_dir*."""
    link.parent.mkdir(parents=True, exist_ok=True)
    rel_target = os.path.relpath(target, link_dir)
    Path(link).symlink_to(rel_target)


def _plan_album(album: _AlbumEntry, target_dir: Path) -> list[_Link]:
    """Plan an album's links: one per existing jpg and vid dir."""
    album_target = target_dir / album.name
    return [
        _Link(album.path / d, album_target / d)
        for d in [
            *(ms.jpg_dir for ms in album.media_sources),
            *(ms.vid_dir for ms in album.media_sources),
        ]
        if (album.path / d).is_dir()
    ]


def _files_by_key(
    browsable_dir: Path,
    media_source: MediaSource,
) -> dict[str, tuple[Path, ...]]:
    """
    Index the files of *browsable_dir* by media key, by its source's key rule.

    The rule follows the media source type, not the filename: a std source
    may hold ``IMG_1234.JPG`` files, which are keyed by stem.
    """
    keyed = sorted(
        (
            (media_source.key_fn(f.name), f)
            for f in (browsable_dir.iterdir() if browsable_dir.is_dir() else ())
            if f.is_file()
        ),
        key=itemgetter(0),
    )
    return {
        key: tuple(f for _, f in group)
        for key, group in groupby(keyed, key=itemgetter(0))
    }


class _BrowsableFiles:
    """
    The files of each album browsable directory, by media key, listed once.

    Collections pick media one ID at a time, often many from the same album,
    and a sub-collection is planned again under each parent: listing and
    stat'ing the directory per media ID would cost its size each time.
    """

    def __init__(self) -> None:
        """Start with no directory listed."""
        self._by_dir: dict[Path, dict[str, tuple[Path, ...]]] = {}

    def matching(self, loc: _MediaLocation, pick_dir: _DirPicker) -> tuple[Path, ...]:
        """Return one media item's files in the directory *pick_dir* names."""
        browsable_dir = loc.album_path / pick_dir(loc.media_source)
        if browsable_dir not in self._by_dir:
            self._by_dir[browsable_dir] = _files_by_key(
                browsable_dir,
                loc.media_source,
            )
        return self._by_dir[browsable_dir].get(loc.key, ())


def _plan_media_files(
    media_ids: tuple[str, ...],
    gallery: _Gallery,
    target_subdir: Path,
    pick_dir: _DirPicker,
    *,
    private: bool,
) -> list[_Link]:
    """
    Plan links to individual media files in target_subdir.

    Those of private albums are left out unless *private*.

    Links are prefixed with the album name and media source to
    prevent collisions when multiple albums or sources contain files
    with the same name (e.g. ``IMG_0001.jpg``).  The resulting name
    is ``{album_name} - {media_source} - {filename}``.
    """
    return [
        _Link(
            f,
            target_subdir
            / f"{loc.album_path.name} - {loc.media_source.name} - {f.name}",
        )
        for mid in media_ids
        for loc in [gallery.media_locations.get(mid)]
        if loc is not None and (private or not loc.private)
        for f in gallery.browsable_files.matching(loc, pick_dir)
    ]


@dataclass(frozen=True)
class _Gallery:
    """Everything collection rendering looks members up in."""

    albums: Mapping[str, _AlbumEntry]
    collections: Mapping[str, _CollectionEntry]
    media_locations: Mapping[str, _MediaLocation]
    browsable_files: _BrowsableFiles


def _plan_collection(
    collection: _CollectionEntry,
    target_dir: Path,
    gallery: _Gallery,
    visited: frozenset[str],
    *,
    private: bool,
) -> tuple[list[_Link], tuple[BrowsableRefreshError, ...]]:
    """
    Plan a collection's links recursively. Returns (links, errors).

    Its private members are left out unless *private*, whether it is rendered
    in the private tree: a public event may hold a private album.
    """
    if collection.collection_id in visited:
        return [], (
            BrowsableRefreshError(
                BrowsableRefreshErrorKind.CYCLE,
                collection.path,
                collection_id=collection.collection_id,
            ),
        )
    col_target = target_dir / collection.name
    album_links = [
        link
        for album_id in collection.album_ids
        for album in [gallery.albums.get(album_id)]
        if album is not None and (private or not album.private)
        for link in _plan_album(album, col_target / "albums")
    ]
    sub_links, sub_errors = _plan_collections(
        [
            sub
            for cid in collection.collection_ids
            for sub in [gallery.collections.get(cid)]
            if sub is not None and (private or not sub.private)
        ],
        lambda _: col_target / "collections",
        gallery,
        visited | {collection.collection_id},
        private=private,
    )
    image_links = _plan_media_files(
        collection.image_ids,
        gallery,
        col_target / "images",
        _image_dir,
        private=private,
    )
    video_links = _plan_media_files(
        collection.video_ids,
        gallery,
        col_target / "videos",
        _video_dir,
        private=private,
    )
    return [*album_links, *sub_links, *image_links, *video_links], sub_errors


def _plan_collections(
    collections: Iterable[_CollectionEntry],
    target_for: Callable[[_CollectionEntry], Path],
    gallery: _Gallery,
    visited: frozenset[str],
    *,
    private: bool = False,
) -> tuple[list[_Link], tuple[BrowsableRefreshError, ...]]:
    """
    Plan several collections; concatenate their links and gather their errors.

    What is inside a private collection is rendered whole, and so is what is
    inside any of them when *private*.
    """
    planned = [
        _plan_collection(
            col,
            target_for(col),
            gallery,
            visited,
            private=private or col.private,
        )
        for col in collections
    ]
    return (
        [link for links, _ in planned for link in links],
        tuple(e for _, errors in planned for e in errors),
    )


def _collection_bucket(col: _CollectionEntry) -> tuple[str, str]:
    return ("by-year", col.year) if col.year is not None else ("all-time", "")


def _album_target_dir(browsable_dir: Path, album: _AlbumEntry) -> Path:
    visibility = "private" if album.private else "public"
    return browsable_dir / visibility / "albums" / "by-year" / album.year


def _collection_target_dir(browsable_dir: Path, col: _CollectionEntry) -> Path:
    visibility = "private" if col.private else "public"
    bucket, sub_path = _collection_bucket(col)
    parts = [visibility, "collections", bucket, *([sub_path] if sub_path else [])]
    return browsable_dir / Path(*parts)


def _dedupe_links(
    links: list[_Link],
) -> tuple[tuple[_Link, ...], tuple[BrowsableRefreshError, ...]]:
    """
    Drop repeated links, and report a link two different targets claim.

    A repeat is expected (an album or collection listed twice among a
    collection's members) and is created once. A collision, such as two
    albums or two collections with the same name in the same place, cannot be
    rendered: creating the second link would fail half-way through the tree.
    """
    targets_by_link = {
        link: tuple(dict.fromkeys(p.target for p in group))
        for link, group in groupby(
            sorted(links, key=attrgetter("link")),
            key=attrgetter("link"),
        )
    }
    return (
        tuple(
            _Link(targets[0], link)
            for link, targets in targets_by_link.items()
            if len(targets) == 1
        ),
        tuple(
            BrowsableRefreshError(
                BrowsableRefreshErrorKind.LINK_COLLISION,
                link,
                targets=targets,
            )
            for link, targets in targets_by_link.items()
            if len(targets) > 1
        ),
    )


def _plan_all(
    gallery: _Gallery,
    browsable_dir: Path,
) -> tuple[list[_Link], tuple[BrowsableRefreshError, ...]]:
    """Plan the links of every album and collection. Returns (links, errors)."""
    album_links = [
        link
        for album in gallery.albums.values()
        for link in _plan_album(album, _album_target_dir(browsable_dir, album))
    ]
    col_links, errors = _plan_collections(
        list(gallery.collections.values()),
        lambda col: _collection_target_dir(browsable_dir, col),
        gallery,
        frozenset(),
    )
    return [*album_links, *col_links], errors


@dataclass(frozen=True)
class BrowsablePlan:
    """
    The browsable tree a refresh renders, planned before anything is removed.

    *render_errors* are the problems planning found that do not stop the
    rendering (a membership cycle, say): they are reported with its result.
    """

    browsable_dir: Path
    links: tuple[_Link, ...]
    albums_rendered: int
    collections_rendered: int
    render_errors: tuple[BrowsableRefreshError, ...] = ()
    dangling_members: tuple[DanglingMember, ...] = ()

    def result(self) -> BrowsableRefreshResult:
        """Return the result of rendering the plan in full."""
        return BrowsableRefreshResult(
            albums_rendered=self.albums_rendered,
            collections_rendered=self.collections_rendered,
            symlinks_created=len(self.links),
            errors=self.render_errors,
            dangling_members=self.dangling_members,
        )


def plan_browsable(gallery_dir: Path) -> BrowsablePlan | BrowsableRefreshResult:
    """
    Plan the browsable directory structure, writing nothing.

    1. Validate the existing browsable/ directory and scan the gallery
    2. Plan the links: albums by year, collections by year/all-time,
       each under public/private

    Unreadable albums or collections, albums or collections sharing an ID,
    and links two targets would claim, are returned as the refusal, a result
    holding the errors; dangling collection members are reported and
    skipped, and a member listed twice is rendered once.
    """
    browsable_dir = gallery_dir / BROWSABLE_DIR
    safety_error = _validate_browsable_dir(browsable_dir)
    if safety_error is not None:
        return BrowsableRefreshResult(errors=(safety_error,))

    albums, media_locations, album_errors = _scan_album_entries(gallery_dir)
    collections, collection_errors = _scan_collection_entries(gallery_dir)
    if album_errors or collection_errors:
        return BrowsableRefreshResult(errors=(*album_errors, *collection_errors))

    gallery = _Gallery(albums, collections, media_locations, _BrowsableFiles())
    dangling = _dangling_members(collections, albums, media_locations)
    planned, render_errors = _plan_all(gallery, browsable_dir)
    links, collisions = _dedupe_links(planned)
    if collisions:
        return BrowsableRefreshResult(errors=collisions, dangling_members=dangling)
    return BrowsablePlan(
        browsable_dir=browsable_dir,
        links=links,
        albums_rendered=len(albums),
        collections_rendered=len(collections),
        render_errors=render_errors,
        dangling_members=dangling,
    )


def carry_out_browsable(plan: BrowsablePlan) -> BrowsableRefreshResult:
    """
    Replace the browsable directory with the links of *plan*.

    A write that fails is reported as a ``FILESYSTEM_ERROR``, and leaves the
    previous tree in place.
    """
    created, write_error = _write_links(plan)
    return replace(
        plan.result(),
        symlinks_created=created,
        errors=(
            *plan.render_errors,
            *([write_error] if write_error is not None else []),
        ),
    )


def refresh_browsable(gallery_dir: Path) -> BrowsableRefreshResult:
    """
    Render the browsable directory structure: plan it, then carry the plan out.

    A refresh the plan refuses removes nothing, and returns the errors.
    """
    match plan_browsable(gallery_dir):
        case BrowsablePlan() as plan:
            return carry_out_browsable(plan)
        case refused:
            return refused


def _write_links(
    plan: BrowsablePlan,
) -> tuple[int, BrowsableRefreshError | None]:
    """
    Replace the browsable directory with the links of *plan*, all or none.

    The tree is built in the gallery's staging area, then swapped in, so
    whoever is browsing the old one never finds it half written. Returns how
    many links are in place and the failure, if any: the old tree then stays.
    """
    gallery_dir = plan.browsable_dir.parent
    staging = staging_dir(gallery_dir, StagingKind.BROWSABLE)
    tree = staging / plan.browsable_dir.name
    try:
        if staging.is_dir():
            shutil.rmtree(staging)
        _, failure = run_until_failure(
            partial(_create_link, plan.browsable_dir, tree),
            plan.links,
        )
        if failure is not None:
            return 0, _write_failed(plan.browsable_dir, failure)
        _put_in_place(tree, plan.browsable_dir)
    except OSError as exc:
        return 0, _write_failed(plan.browsable_dir, exc)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        prune_staging_dir(gallery_dir, StagingKind.BROWSABLE)
    return len(plan.links), None


def _put_in_place(tree: Path, browsable_dir: Path) -> None:
    if browsable_dir.is_symlink():
        # Deleting what it points to is not photree's call.
        raise NotADirectoryError(
            errno.ENOTDIR,
            os.strerror(errno.ENOTDIR),
            str(browsable_dir),
        )
    derived_change(browsable_dir)
    if tree.is_dir():
        replace_dir(tree, browsable_dir)
    elif browsable_dir.is_dir():
        shutil.rmtree(browsable_dir)


def _create_link(browsable_dir: Path, tree: Path, planned: _Link) -> None:
    """Create *planned* in *tree*, reading as it will from *browsable_dir*."""
    _make_relative_symlink(
        planned.target,
        tree / planned.link.relative_to(browsable_dir),
        link_dir=planned.link.parent,
    )


def _write_failed(browsable_dir: Path, exc: OSError) -> BrowsableRefreshError:
    return BrowsableRefreshError(
        BrowsableRefreshErrorKind.FILESYSTEM_ERROR,
        # A rename's error names the staged tree as well as its destination.
        Path(exc.filename)
        if exc.filename is not None and exc.filename2 is None
        else browsable_dir,
        cause=exc,
    )
