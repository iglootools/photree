"""
Render a browsable directory structure with symlinks.

Creates ``<gallery-dir>/browsable/``, whose public and private halves each show
the gallery along its timeline, by era, event, theme, person and selection. Where each
album goes is decided in :mod:`photree.gallery.browsable.layout`.

Called by ``gallery refresh`` after album and collection refresh.
"""

import errno
import os
import shutil
from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from functools import partial
from itertools import groupby
from operator import attrgetter, itemgetter
from pathlib import Path

from photree.album.gps_links import load_linked_gps_tracks
from photree.album.naming import parse_album_name
from photree.album.people.groups import load_people_groups
from photree.album.people.register import load_album_people, load_people
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.media_metadata import load_media_metadata
from photree.album.store.media_source import MediaKey, MediaSource
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.metadata import load_album_metadata
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind, find_theme_dirs
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import (
    CollectionKind,
    CollectionMetadata,
    MemberId,
    MemberType,
)
from photree.common.batch import run_until_failure
from photree.common.filechanges import derived_change
from photree.common.fs import is_system_file
from photree.common.replacement import replace_dir
from photree.foundation.ids import AlbumId, CollectionId, MediaId
from photree.foundation.layout import BROWSABLE_DIR, COLLECTIONS_DIR
from photree.foundation.metadata_io import InvalidMetadataError, read_or_none
from photree.foundation.staging import StagingKind, prune_staging_dir, staging_dir
from photree.gallery.browsable.layout import (
    Contents,
    Layout,
    NamedCollection,
    ShownAlbum,
    ShownSelection,
    plan_layout,
)
from photree.gallery.people.groups import find_group_albums, find_group_member_albums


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

    UNREADABLE_PEOPLE = auto()
    """``path``: invalid file of the people of the gallery, its groups or an album."""

    CYCLE = auto()
    """``path``: event that contains itself, directly or through others."""

    LINK_COLLISION = auto()
    """``path``: link that two different ``targets`` would both claim."""

    FILESYSTEM_ERROR = auto()
    """``path``: what a failed write named, ``cause`` its error; the tree is partial."""


@dataclass(frozen=True)
class BrowsableRefreshError:
    """A problem that stopped part of the browsable tree from being rendered."""

    kind: BrowsableRefreshErrorKind
    path: Path
    collection_id: CollectionId | None = None
    targets: tuple[Path, ...] = ()
    album_id: AlbumId | None = None
    albums: tuple[Path, ...] = ()
    collections: tuple[Path, ...] = ()
    cause: OSError | None = None


@dataclass(frozen=True)
class DanglingMember:
    """
    A collection member ID that resolves to nothing in the gallery.

    Rendering skips it, so it is reported rather than failing the refresh:
    the browsable tree is a derived view and the rest of it is still valid.
    """

    collection_path: Path
    kind: MemberType
    member_id: MemberId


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

    The files macOS writes in a directory shown in Finder are ignored, and go
    with the tree the refresh replaces. Returns an error naming the first regular
    file found, else ``None``.
    """
    regular_file = next(
        (
            path
            for path in (
                browsable_dir.rglob("*") if browsable_dir.exists() else iter(())
            )
            if path.is_file()
            and not path.is_symlink()
            and not is_system_file(path.name)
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
    album_id: AlbumId
    media_sources: tuple[MediaSource, ...]


@dataclass(frozen=True)
class _CollectionEntry:
    """Collection info needed for rendering."""

    path: Path
    kind: CollectionKind | None
    metadata: CollectionMetadata


@dataclass(frozen=True)
class _MediaLocation:
    """Where a media item's browsable files live."""

    album_id: AlbumId
    album_path: Path
    media_source: MediaSource
    key: MediaKey


type _DirPicker = Callable[[MediaSource], str]


def _image_dir(ms: MediaSource) -> str:
    return ms.jpg_dir


def _video_dir(ms: MediaSource) -> str:
    return ms.vid_dir


def _try_scan_album(album_dir: Path) -> _AlbumEntry | BrowsableRefreshError:
    """Scan a single album. Returns its entry or why it cannot be rendered."""
    meta = read_or_none(load_album_metadata, album_dir)
    if meta is None:
        return BrowsableRefreshError(
            BrowsableRefreshErrorKind.ALBUM_MISSING_METADATA,
            album_dir,
        )
    if parse_album_name(album_dir.name) is None:
        return BrowsableRefreshError(
            BrowsableRefreshErrorKind.ALBUM_UNPARSEABLE_NAME,
            album_dir,
        )
    return _AlbumEntry(
        path=album_dir,
        album_id=meta.id,
        media_sources=tuple(discover_media_sources(album_dir)),
    )


def _build_media_locations(album: _AlbumEntry) -> dict[MediaId, _MediaLocation]:
    """Build media ID → browsable file location mappings for one album."""
    media_meta = load_media_metadata(album.path)
    ms_by_name = {ms.name: ms for ms in album.media_sources}
    return (
        {
            mid: _MediaLocation(
                album_id=album.album_id,
                album_path=album.path,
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
    dict[AlbumId, _AlbumEntry],
    dict[MediaId, _MediaLocation],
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


def _paths_by_shared_id[I: str](
    ids_and_paths: Iterable[tuple[I, Path]],
) -> dict[I, tuple[Path, ...]]:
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


def _scan_collection_entries(
    gallery_dir: Path,
) -> tuple[dict[CollectionId, _CollectionEntry], tuple[BrowsableRefreshError, ...]]:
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
        {
            meta.id: _CollectionEntry(col_dir, find_collection_kind(col_dir), meta)
            for col_dir, meta in readable
        },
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
    collections: Mapping[CollectionId, _CollectionEntry],
    albums: Mapping[AlbumId, _AlbumEntry],
    media_locations: Mapping[MediaId, _MediaLocation],
) -> tuple[DanglingMember, ...]:
    """
    Member IDs of every collection that resolve to nothing.

    Computed once per collection, not per place it is shown at, so each
    dangling ID is reported once.
    """
    member_lists: list[
        tuple[
            MemberType,
            Callable[[CollectionMetadata], Sequence[MemberId]],
            Container[MemberId],
        ]
    ] = [
        (MemberType.ALBUM, lambda m: m.albums, albums),
        (MemberType.COLLECTION, lambda m: m.collections, collections),
        (MemberType.IMAGE, lambda m: m.images, media_locations),
        (MemberType.VIDEO, lambda m: m.videos, media_locations),
    ]
    return tuple(
        DanglingMember(collection_path=col.path, kind=kind, member_id=member_id)
        for col in collections.values()
        for kind, members, known in member_lists
        for member_id in members(col.metadata)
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
    """Plan an album's links in *target_dir*: one per existing jpg and vid dir."""
    return [
        _Link(album.path / d, target_dir / d)
        for d in [
            *(ms.jpg_dir for ms in album.media_sources),
            *(ms.vid_dir for ms in album.media_sources),
        ]
        if (album.path / d).is_dir()
    ]


def _files_by_key(
    browsable_dir: Path,
    media_source: MediaSource,
) -> dict[MediaKey, tuple[Path, ...]]:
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

    Selections pick media one ID at a time, often many from the same album:
    listing and stat'ing the directory per media ID would cost its size each
    time.
    """

    def __init__(self) -> None:
        """Start with no directory listed."""
        self._by_dir: dict[Path, dict[MediaKey, tuple[Path, ...]]] = {}

    def matching(self, loc: _MediaLocation, pick_dir: _DirPicker) -> tuple[Path, ...]:
        """Return one media item's files in the directory *pick_dir* names."""
        browsable_dir = loc.album_path / pick_dir(loc.media_source)
        if browsable_dir not in self._by_dir:
            self._by_dir[browsable_dir] = _files_by_key(
                browsable_dir,
                loc.media_source,
            )
        return self._by_dir[browsable_dir].get(loc.key, ())


def _half_dir(browsable_dir: Path, *, private: bool) -> Path:
    """Return the half of the tree that holds what is, or is not, *private*."""
    return browsable_dir / ("private" if private else "public")


def _plan_shown_albums(
    shown_albums: Iterable[ShownAlbum],
    albums: Mapping[AlbumId, _AlbumEntry],
    browsable_dir: Path,
) -> list[_Link]:
    return [
        link
        for shown in shown_albums
        for link in _plan_album(
            albums[shown.album_id],
            _half_dir(browsable_dir, private=shown.private) / shown.directory,
        )
    ]


def _plan_selections(
    shown_selections: Iterable[ShownSelection],
    selections: Mapping[CollectionId, _CollectionEntry],
    media_locations: Mapping[MediaId, _MediaLocation],
    private_ids: frozenset[MemberId],
    browsable_dir: Path,
) -> list[_Link]:
    """
    Plan links to the image and video files of the selections shown.

    A file is private when its selection, there, or its album is: *private_ids*.

    Links are prefixed with the album name and media source to
    prevent collisions when multiple albums or sources contain files
    with the same name (e.g. ``IMG_0001.jpg``).  The resulting name
    is ``{album_name} - {media_source} - {filename}``.
    """
    files = _BrowsableFiles()
    return [
        _Link(
            f,
            _half_dir(browsable_dir, private=private)
            / shown.directory
            / subdir
            / f"{loc.album_path.name} - {loc.media_source.name} - {f.name}",
        )
        for shown in shown_selections
        for selection in [selections[shown.selection_id].metadata]
        for subdir, media_ids, pick_dir in (
            ("images", selection.images, _image_dir),
            ("videos", selection.videos, _video_dir),
        )
        for media_id in media_ids
        for loc in [media_locations.get(media_id)]
        if loc is not None
        for private in [shown.private or loc.album_id in private_ids]
        for f in files.matching(loc, pick_dir)
    ]


def _dedupe_links(
    links: list[_Link],
) -> tuple[tuple[_Link, ...], tuple[BrowsableRefreshError, ...]]:
    """
    Drop repeated links, and report a link two different targets claim.

    A repeat is expected (an album listed twice among an event's members) and
    is created once. A collision, such as two albums or two events with the
    same name in the same place, cannot be rendered: creating the second link
    would fail half-way through the tree.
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


@dataclass(frozen=True)
class _PeopleAlbums:
    """The albums of each person, of each group and of anyone of it, by name."""

    people: Mapping[str, frozenset[AlbumId]]
    groups: Mapping[str, frozenset[AlbumId]]
    group_members: Mapping[str, frozenset[AlbumId]]


def _scan_people(
    gallery_dir: Path,
    albums: Mapping[AlbumId, _AlbumEntry],
) -> _PeopleAlbums | tuple[BrowsableRefreshError, ...]:
    """
    Return whose each album is, or an error per file of people that is invalid.

    Someone the gallery does not have is left out: ``gallery check`` reports them.
    """
    errors: list[BrowsableRefreshError] = []

    def read[T](load: Callable[[Path], T], directory: Path, default: T) -> T:
        try:
            return load(directory)
        except InvalidMetadataError as exc:
            errors.append(
                BrowsableRefreshError(
                    BrowsableRefreshErrorKind.UNREADABLE_PEOPLE,
                    exc.path,
                ),
            )
            return default

    known = read(load_people, gallery_dir, {})
    groups = read(load_people_groups, gallery_dir, ())
    attendance = {
        album_id: read(load_album_people, album.path, ())
        for album_id, album in albums.items()
    }
    attended = {
        person_id: frozenset(a for a, _ in pairs)
        for person_id, pairs in groupby(
            sorted(
                ((a, p) for a, people in attendance.items() for p in people),
                key=itemgetter(1),
            ),
            key=itemgetter(1),
        )
    }
    return tuple(errors) or _PeopleAlbums(
        {p.name: attended.get(p.id, frozenset()) for p in known.values()},
        find_group_albums(groups, attendance),
        find_group_member_albums(groups, attendance),
    )


def _of_kind(
    collections: Mapping[CollectionId, _CollectionEntry],
    kind: CollectionKind,
) -> dict[CollectionId, NamedCollection]:
    return {
        cid: NamedCollection(c.path.name, c.metadata, find_theme_dirs(c.path.resolve()))
        for cid, c in collections.items()
        if c.kind == kind
    }


def _plan_albums_layout(
    albums: Mapping[AlbumId, _AlbumEntry],
    collections: Mapping[CollectionId, _CollectionEntry],
    gps_tracks: Mapping[AlbumId, tuple[Path, ...]],
    people: _PeopleAlbums,
) -> Layout:
    return plan_layout(
        Contents(
            albums={aid: album.path.name for aid, album in albums.items()},
            events=_of_kind(collections, CollectionKind.EVENT),
            eras=_of_kind(collections, CollectionKind.ERA),
            themes=_of_kind(collections, CollectionKind.THEME),
            selections=_of_kind(collections, CollectionKind.SELECTION),
            gps_tracks=gps_tracks,
            people=people.people,
            people_groups=people.groups,
            people_group_members=people.group_members,
        ),
    )


@dataclass(frozen=True)
class BrowsablePlan:
    """
    The browsable tree a refresh renders, planned before anything is removed.

    *render_errors* are the problems planning found that do not stop the
    rendering (events in a cycle, say): they are reported with its result.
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
    2. Plan the links of the albums, the selections and the GPS tracks, each
       under public/ or private/

    Unreadable albums, collections or people, albums or collections sharing an ID,
    and links two targets would claim, are returned as the refusal, a result
    holding the errors; dangling collection members are reported and
    skipped, and a member listed twice is rendered once. A collection without
    a kind is not rendered: the refresh of the collections reports it.
    """
    browsable_dir = gallery_dir / BROWSABLE_DIR
    safety_error = _validate_browsable_dir(browsable_dir)
    if safety_error is not None:
        return BrowsableRefreshResult(errors=(safety_error,))

    albums, media_locations, album_errors = _scan_album_entries(gallery_dir)
    collections, collection_errors = _scan_collection_entries(gallery_dir)
    if album_errors or collection_errors:
        return BrowsableRefreshResult(errors=(*album_errors, *collection_errors))
    people = _scan_people(gallery_dir, albums)
    if not isinstance(people, _PeopleAlbums):
        return BrowsableRefreshResult(errors=people)

    dangling = _dangling_members(collections, albums, media_locations)
    layout = _plan_albums_layout(
        albums,
        collections,
        load_linked_gps_tracks(
            gallery_dir,
            {album_id: album.path for album_id, album in albums.items()},
        ),
        people,
    )
    planned = [
        *_plan_shown_albums(layout.albums, albums, browsable_dir),
        *_plan_selections(
            layout.selections,
            collections,
            media_locations,
            layout.private_ids,
            browsable_dir,
        ),
        *(
            _Link(
                shown.track,
                _half_dir(browsable_dir, private=shown.private) / shown.directory,
            )
            for shown in layout.gps_tracks
        ),
    ]
    links, collisions = _dedupe_links(planned)
    if collisions:
        return BrowsableRefreshResult(errors=collisions, dangling_members=dangling)
    return BrowsablePlan(
        browsable_dir=browsable_dir,
        links=links,
        albums_rendered=len(albums),
        collections_rendered=len(collections),
        render_errors=tuple(
            BrowsableRefreshError(
                BrowsableRefreshErrorKind.CYCLE,
                collections[event_id].path,
                collection_id=event_id,
            )
            for event_id in layout.cyclic_events
        ),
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
