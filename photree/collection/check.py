"""
Collection validation checks.

Validates:
- The collection's folder name follows the naming convention
- The collection is in the directory of a kind, and lists only what one of its
  kind may hold
- The collection's ID and those of its members are valid ones
- All member IDs (album, collection, image, video) exist in the gallery
- An album or an event is in one event at most
- An era has a thread and periods, no date in its name, and lists what starts
  during them
- A theme is in the directory of a category, has a name of its own, and lists
  what its filter matches
- An event has the date of what it holds, and never contains itself
- A selection is of a collection of the gallery, if of any
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.album.naming import ParsedAlbumName, parse_album_name
from photree.album.people.groups import PeopleGroup, load_people_groups
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.media_metadata import MediaMetadata, load_media_metadata
from photree.album.store.metadata import load_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.collection.eras.members import (
    Timeline,
    build_timeline,
    compute_era_contents,
    compute_era_date,
    compute_era_members,
)
from photree.collection.events.dates import compute_event_dates
from photree.collection.membership import (
    closes_cycle,
    compute_holders,
    reachable_collections,
)
from photree.collection.naming import check_collection_naming, parse_collection_name
from photree.collection.settings import has_period
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind, find_theme_category
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import (
    MEMBER_TYPES,
    CollectionKind,
    CollectionMetadata,
    MemberId,
    MemberType,
)
from photree.collection.themes.loading import load_album_facts
from photree.collection.themes.query.evaluation import compute_theme_matches
from photree.collection.themes.query.facts import AlbumFacts
from photree.collection.themes.references import (
    find_unknown_eras,
    find_unknown_groups,
    find_unknown_regions,
)
from photree.collection.themes.regions import Region, load_regions
from photree.dates import is_valid_date
from photree.foundation.external_id import is_valid_id
from photree.foundation.ids import AlbumId, CollectionId, MediaId, RegionId
from photree.foundation.layout import COLLECTIONS_DIR, THEMES_DIR
from photree.foundation.metadata_io import InvalidMetadataError
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules, normalize_text
from photree.foundation.naming import NamingIssue


class CollectionIssueCode(StrEnum):
    """Kind of a collection check issue (a StrEnum, so it compares to str)."""

    NAMING = auto()
    NO_KIND = auto()
    NO_CATEGORY = auto()
    NO_METADATA = auto()
    INVALID_METADATA = auto()
    INVALID_ID = auto()
    INVALID_MEMBER_ID = auto()
    MEMBER_NOT_ALLOWED = auto()
    MISSING_ALBUM = auto()
    MISSING_COLLECTION = auto()
    MISSING_IMAGE = auto()
    MISSING_VIDEO = auto()
    IN_ANOTHER_EVENT = auto()
    EVENT_DATE_DIFFERS = auto()
    MEMBERSHIP_CYCLE = auto()
    INCOMPLETE_ERA = auto()
    ERA_DATE_DIFFERS = auto()
    ERA_OUT_OF_DATE = auto()
    THEME_OUT_OF_DATE = auto()
    THEME_WITHOUT_FILTER = auto()
    THEME_NAME_TAKEN = auto()
    UNKNOWN_REGION = auto()
    UNKNOWN_ERA = auto()
    UNKNOWN_GROUP = auto()
    MISSING_SUBJECT = auto()
    MISSING_SUBJECT_PERIOD = auto()


@dataclass(frozen=True)
class CollectionCheckIssue:
    """
    One problem found in a collection: its kind and the fields describing it.

    Fields beyond ``code`` are only set for some codes:

    - ``member_type`` and ``member_id`` (internal ID) for the member a
      MISSING_*, INVALID_MEMBER_ID, MEMBER_NOT_ALLOWED, IN_ANOTHER_EVENT
      or MEMBERSHIP_CYCLE issue is about
    - ``invalid_id`` for INVALID_ID, the collection's own ID as it is written
    - ``collection_kind`` for MEMBER_NOT_ALLOWED
    - ``other_event`` (its directory name) for IN_ANOTHER_EVENT
    - ``other_theme`` (its directories below ``themes/``) for THEME_NAME_TAKEN
    - ``region`` (its ID) for UNKNOWN_REGION
    - ``era`` (its internal ID) for UNKNOWN_ERA
    - ``group`` (its name) for UNKNOWN_GROUP
    - ``name_date`` (``None`` when the name has none) and ``expected_date`` for
      EVENT_DATE_DIFFERS and ERA_DATE_DIFFERS
    - ``metadata_error`` for INVALID_METADATA
    - ``naming_issue`` for NAMING, one issue per problem with the folder name

    The message is rendered by :mod:`photree.collection.output`.
    """

    code: CollectionIssueCode
    member_type: MemberType | None = None
    member_id: MemberId | None = None
    invalid_id: CollectionId | None = None
    collection_kind: CollectionKind | None = None
    other_event: str | None = None
    other_theme: str | None = None
    region: RegionId | None = None
    era: CollectionId | None = None
    group: str | None = None
    name_date: str | None = None
    expected_date: str | None = None
    metadata_error: InvalidMetadataError | None = None
    naming_issue: NamingIssue | None = None


@dataclass(frozen=True)
class CollectionCheckResult:
    """The issues found in one collection directory."""

    collection_dir: Path
    issues: tuple[CollectionCheckIssue, ...]

    @property
    def success(self) -> bool:
        """Whether the collection has no issues."""
        return len(self.issues) == 0


@dataclass(frozen=True)
class _AlbumEntry:
    path: Path
    id: AlbumId
    parsed: ParsedAlbumName | None
    media: MediaMetadata | None


@dataclass(frozen=True)
class _CollectionEntry:
    path: Path
    kind: CollectionKind | None
    meta: CollectionMetadata


@dataclass(frozen=True)
class _GalleryLookup:
    album_ids: frozenset[AlbumId]
    collections: Mapping[CollectionId, _CollectionEntry]
    themes_dir: Path
    events: Mapping[CollectionId, _CollectionEntry]
    # The events that list an album or an event.
    event_holders: Mapping[MemberId, tuple[CollectionId, ...]]
    # The date its members give an event, for the events outside any cycle.
    event_dates: Mapping[CollectionId, str]
    timeline: Timeline
    # What the filters look at, empty when no theme has one.
    album_facts: AlbumFacts
    regions: Mapping[RegionId, Region] | InvalidMetadataError
    groups: tuple[PeopleGroup, ...] | InvalidMetadataError
    image_ids: frozenset[MediaId]
    video_ids: frozenset[MediaId]
    # Albums whose album or media metadata cannot be read: what they hold is
    # missing from the lookup, so a member they hold may read as missing.
    unreadable_albums: tuple[Path, ...] = ()

    def closes_cycle(
        self,
        collection_id: CollectionId,
        member_id: CollectionId,
    ) -> bool:
        """Whether *collection_id* contains itself through its member *member_id*."""
        return closes_cycle(
            collection_id,
            member_id,
            {event_id: e.meta.collections for event_id, e in self.events.items()},
        )


def _try_load[T](load: Callable[[Path], T | None], album_dir: Path) -> T | bool | None:
    """Return what *load* reads, ``None`` when absent, ``False`` when unreadable."""
    try:
        return load(album_dir)
    except InvalidMetadataError:
        return False


@dataclass(frozen=True)
class _ScannedAlbum:
    entry: _AlbumEntry | None  # None when the album has no readable album.yaml
    readable: bool


def _scan_album(album_dir: Path) -> _ScannedAlbum:
    meta = _try_load(load_album_metadata, album_dir)
    media = (
        _try_load(load_media_metadata, album_dir)
        if isinstance(meta, AlbumMetadata)
        else None
    )
    return _ScannedAlbum(
        entry=(
            _AlbumEntry(
                album_dir,
                meta.id,
                parse_album_name(album_dir.name),
                media if isinstance(media, MediaMetadata) else None,
            )
            if isinstance(meta, AlbumMetadata)
            else None
        ),
        readable=meta is not False and media is not False,
    )


def _scan_albums(gallery_dir: Path) -> tuple[list[_AlbumEntry], tuple[Path, ...]]:
    """
    Return the albums that were read, and the directories of those that were not.

    An album whose metadata is corrupt is kept out of the lookup rather than
    aborting every collection check: the album's own check reports why, and
    the collection commands point the user to it.
    """
    scanned = [
        (album_dir, _scan_album(album_dir))
        for album_dir in discover_gallery_albums(gallery_dir)
    ]
    return (
        [s.entry for _, s in scanned if s.entry is not None],
        tuple(album_dir for album_dir, s in scanned if not s.readable),
    )


def _load_collection_or_none(collection_dir: Path) -> CollectionMetadata | None:
    # A corrupt collection.yaml is left out of the *lookup* only: its own
    # check_collection() reports it as an "invalid-metadata" issue, so it is
    # never silently ignored.
    try:
        return load_collection_metadata(collection_dir)
    except InvalidMetadataError:
        return None


def _scan_collections(gallery_dir: Path) -> list[_CollectionEntry]:
    return [
        _CollectionEntry(col_dir, find_collection_kind(col_dir), meta)
        for col_dir in discover_collections(gallery_dir / COLLECTIONS_DIR)
        for meta in [_load_collection_or_none(col_dir)]
        if meta is not None
    ]


def _media_ids(albums: list[_AlbumEntry], *, videos: bool) -> frozenset[MediaId]:
    """Return the ID of each image (or video) of *albums*."""
    return frozenset(
        mid
        for album in albums
        if album.media is not None
        for source in album.media.media_sources.values()
        for mid in (source.videos if videos else source.images)
    )


def _load_regions(gallery_dir: Path) -> dict[RegionId, Region] | InvalidMetadataError:
    try:
        return load_regions(gallery_dir)
    except InvalidMetadataError as exc:
        return exc


def _load_groups(gallery_dir: Path) -> tuple[PeopleGroup, ...] | InvalidMetadataError:
    try:
        return load_people_groups(gallery_dir)
    except InvalidMetadataError as exc:
        return exc


def _acyclic(
    events: Mapping[CollectionId, _CollectionEntry],
) -> dict[CollectionId, CollectionMetadata]:
    """Return the metadata of the events that reach no cycle, whose dates end."""
    members = {event_id: e.meta.collections for event_id, e in events.items()}
    looping = {
        event_id
        for event_id, subs in members.items()
        if any(closes_cycle(event_id, sub, members) for sub in subs)
    }
    return {
        event_id: e.meta
        for event_id, e in events.items()
        if not looping & reachable_collections(event_id, members)
    }


def build_gallery_lookup(gallery_dir: Path) -> _GalleryLookup:
    """
    Scan *gallery_dir* once and index what every collection check looks up.

    Reads the metadata of every album, its media and every collection, so one
    lookup can be shared by all the collections checked in the gallery. An
    album or collection whose metadata cannot be read is left out; the
    albums are listed in ``unreadable_albums``.
    """
    albums, unreadable_albums = _scan_albums(gallery_dir)
    collections = _scan_collections(gallery_dir)
    events = {c.meta.id: c for c in collections if c.kind is CollectionKind.EVENT}
    album_dates = {
        a.id: a.parsed.date
        for a in albums
        if a.parsed is not None and is_valid_date(a.parsed.date)
    }
    event_dates = compute_event_dates(_acyclic(events), album_dates)
    regions = _load_regions(gallery_dir)
    groups = _load_groups(gallery_dir)
    timeline = build_timeline(
        {event_id: e.meta for event_id, e in events.items()},
        album_dates,
        {
            event_id: event_date
            for event_id, e in events.items()
            for event_date in [
                event_dates.get(event_id, parse_collection_name(e.path.name).date),
            ]
            if event_date is not None
        },
    )
    return _GalleryLookup(
        album_ids=frozenset(a.id for a in albums),
        collections={c.meta.id: c for c in collections},
        themes_dir=(gallery_dir / COLLECTIONS_DIR / THEMES_DIR).resolve(),
        events=events,
        event_holders=compute_holders(
            {
                event_id: (*e.meta.albums, *e.meta.collections)
                for event_id, e in events.items()
            },
        ),
        event_dates=event_dates,
        timeline=timeline,
        album_facts=load_album_facts(
            gallery_dir,
            {a.id: a.path for a in albums},
            [c.meta for c in collections if c.kind is CollectionKind.THEME],
            regions if isinstance(regions, dict) else {},
            compute_era_contents(
                {
                    c.meta.id: c.meta
                    for c in collections
                    if c.kind is CollectionKind.ERA
                },
                {event_id: e.meta for event_id, e in events.items()},
                timeline,
            ),
            groups=groups if isinstance(groups, tuple) else (),
        ),
        image_ids=_media_ids(albums, videos=False),
        video_ids=_media_ids(albums, videos=True),
        regions=regions,
        groups=groups,
        unreadable_albums=unreadable_albums,
    )


def _check_missing_ids[I: MemberId](
    ids: list[I],
    known: frozenset[I],
    code: CollectionIssueCode,
    member_type: MemberType,
) -> list[CollectionCheckIssue]:
    return [
        CollectionCheckIssue(
            code if is_valid_id(mid) else CollectionIssueCode.INVALID_MEMBER_ID,
            member_type=member_type,
            member_id=mid,
        )
        for mid in ids
        if mid not in known
    ]


def _check_own_id(metadata: CollectionMetadata) -> list[CollectionCheckIssue]:
    return (
        []
        if is_valid_id(metadata.id)
        else [
            CollectionCheckIssue(
                CollectionIssueCode.INVALID_ID,
                invalid_id=metadata.id,
            ),
        ]
    )


def _check_member_existence(
    metadata: CollectionMetadata,
    lookup: _GalleryLookup,
) -> list[CollectionCheckIssue]:
    return [
        *_check_missing_ids(
            metadata.albums,
            lookup.album_ids,
            CollectionIssueCode.MISSING_ALBUM,
            MemberType.ALBUM,
        ),
        *_check_missing_ids(
            metadata.collections,
            frozenset(lookup.collections),
            CollectionIssueCode.MISSING_COLLECTION,
            MemberType.COLLECTION,
        ),
        *_check_missing_ids(
            metadata.images,
            lookup.image_ids,
            CollectionIssueCode.MISSING_IMAGE,
            MemberType.IMAGE,
        ),
        *_check_missing_ids(
            metadata.videos,
            lookup.video_ids,
            CollectionIssueCode.MISSING_VIDEO,
            MemberType.VIDEO,
        ),
    ]


def _check_member_types(
    kind: CollectionKind,
    metadata: CollectionMetadata,
    lookup: _GalleryLookup,
) -> list[CollectionCheckIssue]:
    """Report the members a collection of this kind may not hold."""
    return [
        CollectionCheckIssue(
            CollectionIssueCode.MEMBER_NOT_ALLOWED,
            member_type=member_type,
            member_id=member_id,
            collection_kind=kind,
        )
        for member_type, member_ids in metadata.members().items()
        for member_id in member_ids
        if member_type not in MEMBER_TYPES[kind]
        # Only events nest, and only in events.
        or (
            member_type is MemberType.COLLECTION
            and member_id in lookup.collections
            and member_id not in lookup.events
        )
    ]


def _check_one_event_each(
    metadata: CollectionMetadata,
    lookup: _GalleryLookup,
) -> list[CollectionCheckIssue]:
    """Report the members of an event that another event lists too."""
    return [
        CollectionCheckIssue(
            CollectionIssueCode.IN_ANOTHER_EVENT,
            member_type=member_type,
            member_id=member_id,
            other_event=lookup.events[other].path.name,
        )
        for member_type, member_ids in (
            (MemberType.ALBUM, metadata.albums),
            (MemberType.COLLECTION, metadata.collections),
        )
        for member_id in dict.fromkeys(member_ids)
        for other in lookup.event_holders.get(member_id, ())
        if other != metadata.id
    ]


def _check_event_date(
    collection_dir: Path,
    metadata: CollectionMetadata,
    lookup: _GalleryLookup,
) -> list[CollectionCheckIssue]:
    """Report an event whose name does not have the date of its members."""
    event_date = parse_collection_name(collection_dir.name).date
    members_date = lookup.event_dates.get(metadata.id)
    return (
        [
            CollectionCheckIssue(
                CollectionIssueCode.EVENT_DATE_DIFFERS,
                name_date=event_date,
                expected_date=members_date,
            ),
        ]
        if members_date is not None and event_date != members_date
        else []
    )


def _check_membership_cycle(
    metadata: CollectionMetadata,
    lookup: _GalleryLookup,
) -> list[CollectionCheckIssue]:
    """
    Report each nested event through which this event contains itself.

    A cycle cannot be rendered as nested directories, so ``gallery refresh``
    fails on it; reporting it here lets ``gallery check`` catch it first.
    """
    return [
        CollectionCheckIssue(
            CollectionIssueCode.MEMBERSHIP_CYCLE,
            member_type=MemberType.COLLECTION,
            member_id=cid,
        )
        for cid in dict.fromkeys(metadata.collections)
        if lookup.closes_cycle(metadata.id, cid)
    ]


def _check_era(
    collection_dir: Path,
    metadata: CollectionMetadata,
    lookup: _GalleryLookup,
) -> list[CollectionCheckIssue]:
    """Report the settings an era lacks, or what its periods do not give it."""
    if metadata.thread is None or metadata.periods in (None, []):
        return [CollectionCheckIssue(CollectionIssueCode.INCOMPLETE_ERA)]
    members = compute_era_members(metadata.periods, lookup.timeline)
    name_date = parse_collection_name(collection_dir.name).date
    era_date = compute_era_date(metadata.periods)
    return [
        *(
            [
                CollectionCheckIssue(
                    CollectionIssueCode.ERA_DATE_DIFFERS,
                    name_date=name_date,
                    expected_date=era_date,
                ),
            ]
            if name_date != era_date
            else []
        ),
        *(
            [CollectionCheckIssue(CollectionIssueCode.ERA_OUT_OF_DATE)]
            if (set(metadata.albums), set(metadata.collections))
            != (set(members.albums), set(members.events))
            else []
        ),
    ]


def _check_theme_place(
    theme_dir: Path,
    lookup: _GalleryLookup,
) -> list[CollectionCheckIssue]:
    """Report a theme in no category, and the others of its name, if any."""
    themes = [
        c.path.resolve()
        for c in lookup.collections.values()
        if c.kind is CollectionKind.THEME
    ]
    return [
        *(
            [CollectionCheckIssue(CollectionIssueCode.NO_CATEGORY)]
            if find_theme_category(theme_dir) is None
            else []
        ),
        *(
            CollectionCheckIssue(
                CollectionIssueCode.THEME_NAME_TAKEN,
                other_theme=str(other.relative_to(lookup.themes_dir)),
            )
            for other in themes
            if other != theme_dir
            and normalize_text(other.name) == normalize_text(theme_dir.name)
        ),
    ]


def _check_theme(
    metadata: CollectionMetadata,
    lookup: _GalleryLookup,
) -> list[CollectionCheckIssue]:
    """Report a theme that does not hold only what its filter matches, or cannot."""
    if metadata.filter is None:
        return [CollectionCheckIssue(CollectionIssueCode.THEME_WITHOUT_FILTER)]
    if metadata.filter.regions:
        if isinstance(lookup.regions, InvalidMetadataError):
            return [
                CollectionCheckIssue(
                    CollectionIssueCode.INVALID_METADATA,
                    metadata_error=lookup.regions,
                ),
            ]
        if unknown := find_unknown_regions(metadata, lookup.regions):
            return [
                CollectionCheckIssue(CollectionIssueCode.UNKNOWN_REGION, region=region)
                for region in unknown
            ]
    if unknown_eras := find_unknown_eras(metadata, lookup.album_facts.eras):
        return [
            CollectionCheckIssue(CollectionIssueCode.UNKNOWN_ERA, era=era)
            for era in unknown_eras
        ]
    if metadata.filter.groups:
        if isinstance(lookup.groups, InvalidMetadataError):
            return [
                CollectionCheckIssue(
                    CollectionIssueCode.INVALID_METADATA,
                    metadata_error=lookup.groups,
                ),
            ]
        if unknown_groups := find_unknown_groups(metadata, lookup.album_facts.groups):
            return [
                CollectionCheckIssue(CollectionIssueCode.UNKNOWN_GROUP, group=name)
                for name in unknown_groups
            ]
    matches = compute_theme_matches(
        metadata,
        lookup.album_facts,
        {event_id: event.meta for event_id, event in lookup.events.items()},
    )
    return (
        [CollectionCheckIssue(CollectionIssueCode.THEME_OUT_OF_DATE)]
        if matches != metadata.matched
        else []
    )


def _check_subject(
    metadata: CollectionMetadata,
    lookup: _GalleryLookup,
) -> list[CollectionCheckIssue]:
    """Report a selection of a collection, or of a period, that is not there."""
    if metadata.of is None:
        return []
    subject = lookup.collections.get(metadata.of.collection)
    if subject is None or subject.kind in (None, CollectionKind.SELECTION):
        return [CollectionCheckIssue(CollectionIssueCode.MISSING_SUBJECT)]
    if metadata.of.period is not None and not has_period(
        subject.meta,
        metadata.of.period,
    ):
        return [CollectionCheckIssue(CollectionIssueCode.MISSING_SUBJECT_PERIOD)]
    return []


def _load_for_check(
    collection_dir: Path,
) -> CollectionMetadata | CollectionCheckIssue:
    """Return the collection's metadata, or the issue that makes it unusable."""
    try:
        metadata = load_collection_metadata(collection_dir)
    except InvalidMetadataError as exc:
        return CollectionCheckIssue(
            CollectionIssueCode.INVALID_METADATA,
            metadata_error=exc,
        )
    return (
        metadata
        if metadata is not None
        else CollectionCheckIssue(CollectionIssueCode.NO_METADATA)
    )


def _kind_issues(
    collection_dir: Path,
    metadata: CollectionMetadata,
    lookup: _GalleryLookup,
) -> tuple[CollectionCheckIssue, ...]:
    """Return what breaks the rules of the collection's kind."""
    kind = find_collection_kind(collection_dir)
    match kind:
        case None:
            return (CollectionCheckIssue(CollectionIssueCode.NO_KIND),)
        case CollectionKind.EVENT:
            return (
                *_check_member_types(kind, metadata, lookup),
                *_check_one_event_each(metadata, lookup),
                *_check_membership_cycle(metadata, lookup),
                *_check_event_date(collection_dir, metadata, lookup),
            )
        case CollectionKind.ERA:
            return (
                *_check_member_types(kind, metadata, lookup),
                *_check_era(collection_dir, metadata, lookup),
            )
        case CollectionKind.THEME:
            return (
                *_check_theme_place(collection_dir, lookup),
                *_check_member_types(kind, metadata, lookup),
                *_check_theme(metadata, lookup),
            )
        case CollectionKind.SELECTION:
            return (
                *_check_member_types(kind, metadata, lookup),
                *_check_subject(metadata, lookup),
            )


def check_collection(
    collection_dir: Path,
    lookup: _GalleryLookup,
    name_rules: NameRules = NO_REPLACEMENTS,
) -> CollectionCheckResult:
    """
    Check one collection against the gallery indexed in *lookup*.

    A missing or unreadable metadata file is reported as an issue, not raised.
    The folder name is checked either way, against the gallery's *name_rules* too.
    """
    resolved = collection_dir.resolve()
    naming = tuple(
        CollectionCheckIssue(CollectionIssueCode.NAMING, naming_issue=issue)
        for issue in check_collection_naming(
            resolved.name,
            name_rules,
            era=find_collection_kind(resolved) is CollectionKind.ERA,
        )
    )
    match _load_for_check(collection_dir):
        case CollectionCheckIssue() as issue:
            issues: tuple[CollectionCheckIssue, ...] = (issue,)
        case metadata:
            issues = (
                *_check_own_id(metadata),
                *_check_member_existence(metadata, lookup),
                *_kind_issues(resolved, metadata, lookup),
            )
    return CollectionCheckResult(
        collection_dir=collection_dir,
        issues=(*naming, *issues),
    )


def check_all_collections(
    gallery_dir: Path,
    lookup: _GalleryLookup,
    name_rules: NameRules = NO_REPLACEMENTS,
) -> list[CollectionCheckResult]:
    """
    Check every collection in *gallery_dir*, one result per collection directory.

    *lookup* is :func:`build_gallery_lookup` of the same gallery; the caller
    builds it so it can also report the albums the lookup could not read.
    """
    return [
        check_collection(col_dir, lookup, name_rules)
        for col_dir in discover_collections(gallery_dir / COLLECTIONS_DIR)
    ]
