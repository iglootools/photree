"""
Decide what goes where in the ``browsable/`` tree, and what is private.

``browsable/public/`` and ``browsable/private/`` have the same directories, and
each album is in one of them only: see :attr:`Layout.private_ids`. The paths
here are those below either.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from itertools import count
from pathlib import Path, PurePath

from photree.album.naming import parse_album_name, reconstruct_name
from photree.collection.membership import (
    closes_cycle,
    compute_held,
    compute_holders,
    reachable_collections,
)
from photree.collection.naming import parse_collection_name, parse_collection_year
from photree.collection.store.protocol import (
    CATEGORY_DIRS,
    CollectionMetadata,
    EraPeriod,
    MemberId,
    ThemeCategory,
    ThemeMatches,
)
from photree.dates import date_range, is_date_range
from photree.foundation.ids import AlbumId, CollectionId
from photree.foundation.name_rules import normalize_text

TIMELINE_DIR = "timeline"
ERAS_DIR = "eras"
THEMES_DIR = "themes"
EVENTS_DIR = "events"
SELECTIONS_DIR = "selections"

GPS_TRACKS_DIR = "gps-tracks"
"""Where the GPS tracks of an event go, inside it."""

PEOPLE_DIR = PurePath(
    THEMES_DIR,
    CATEGORY_DIRS[ThemeCategory.PEOPLE],
    "By person",
)
"""Where each person has a directory, as if they were a theme."""

PEOPLE_GROUPS_DIR = PEOPLE_DIR.with_name("By group")
"""Where each group of people has one."""

PEOPLE_GROUP_MEMBERS_DIR = PEOPLE_DIR.with_name("By group member")
"""Where each group has another, of the albums with anyone of it."""

UNDATED_DIR = "undated"
"""Where an event without a date goes, instead of its year or its length."""

_LENGTH_DIRS = ((1, "1-day"), (6, "2-to-6-days"))
"""The most days of an event in each directory, but for the last one."""

_LONGEST_DIR = "7-days-or-more"


@dataclass(frozen=True)
class NamedCollection:
    """A collection's directory name and metadata."""

    name: str
    metadata: CollectionMetadata
    theme_dirs: tuple[str, ...] = ()
    """The category of a theme and the folders it is in, outermost first."""


@dataclass(frozen=True)
class Contents:
    """The albums of a gallery, by ID, and its collections of each kind."""

    albums: Mapping[AlbumId, str]
    """The directory name of each album."""

    events: Mapping[CollectionId, NamedCollection]
    eras: Mapping[CollectionId, NamedCollection]
    themes: Mapping[CollectionId, NamedCollection]
    selections: Mapping[CollectionId, NamedCollection]

    gps_tracks: Mapping[AlbumId, Sequence[Path]] = field(default_factory=dict)
    """The directories of the GPS tracks each album links to."""

    people: Mapping[str, frozenset[AlbumId]] = field(default_factory=dict)
    """The albums each person was in, by the person's name."""

    people_groups: Mapping[str, frozenset[AlbumId]] = field(default_factory=dict)
    """The albums of each group of people, by the group's name."""

    people_group_members: Mapping[str, frozenset[AlbumId]] = field(
        default_factory=dict,
    )
    """The albums with anyone of each group, by the group's name."""


@dataclass(frozen=True)
class ShownAlbum:
    """An album at one of its places in the tree."""

    album_id: AlbumId
    directory: PurePath
    private: bool


@dataclass(frozen=True)
class ShownSelection:
    """
    The images and videos of a selection at one of its places in the tree.

    One that is not *private* may hold media that are: see
    :attr:`Layout.private_ids`.
    """

    selection_id: CollectionId
    directory: PurePath
    private: bool


@dataclass(frozen=True)
class ShownGpsTrack:
    """
    A GPS track at one of its places in the tree.

    It is as private as the album that links to it.
    """

    track: Path
    directory: PurePath
    private: bool


type Shown = ShownAlbum | ShownSelection | ShownGpsTrack


@dataclass(frozen=True)
class Layout:
    """Where what a gallery holds goes in the browsable tree."""

    albums: tuple[ShownAlbum, ...]
    selections: tuple[ShownSelection, ...]
    gps_tracks: tuple[ShownGpsTrack, ...]

    private_ids: frozenset[MemberId]
    """The private albums and events, and all that a private event holds."""

    cyclic_events: tuple[CollectionId, ...]
    """Events that contain themselves; what they hold is shown without them."""


def event_length_dir(name: str) -> str:
    """
    Return the directory of ``events/`` for an event named *name*.

    A month or a year alone is a date known roughly, not a length, so it counts
    as one day.
    """
    spec = parse_collection_name(name).date
    days = date_range(spec) if spec is not None else None
    if spec is None or days is None:
        return UNDATED_DIR
    length = (days[1] - days[0]).days + 1 if is_date_range(spec) else 1
    return next(
        (directory for most, directory in _LENGTH_DIRS if length <= most),
        _LONGEST_DIR,
    )


def _name_without_series(album_name: str, event_title: str) -> str:
    """Return *album_name* without its series, when that is *event_title*."""
    parsed = parse_album_name(album_name)
    return (
        reconstruct_name(replace(parsed, series=None))
        if parsed is not None
        and parsed.series is not None
        and normalize_text(parsed.series) == normalize_text(event_title)
        else album_name
    )


def names_inside_event(
    event_name: str,
    album_names: Mapping[AlbumId, str],
    nested_names: Iterable[str] = (),
) -> dict[AlbumId, str]:
    """
    Return the name each album of an event is shown under, by album ID.

    An album's series repeats the event's title, so it is left out. The albums
    left with the name of another entry, on a filesystem that ignores case, are
    numbered, as the parts of a day are. One that has a part already keeps its
    full name instead.
    """
    title = parse_collection_name(event_name).title
    short = {
        album_id: _name_without_series(name, title)
        for album_id, name in album_names.items()
    }
    counts = Counter(n.casefold() for n in (*short.values(), *nested_names))
    parsed = {album_id: parse_album_name(name) for album_id, name in short.items()}
    parts = {(p.date, p.part) for p in parsed.values() if p is not None}
    alike = sorted(
        (
            (p, album_names[album_id], album_id)
            for album_id, p in parsed.items()
            if p is not None and counts[short[album_id].casefold()] > 1
        ),
        key=lambda album: (album[0].date, album[1]),
    )
    free = {
        spec: (n for n in map("{:02}".format, count(1)) if (spec, n) not in parts)
        for spec in {p.date for p, _, _ in alike}
    }
    return short | {
        album_id: (
            reconstruct_name(replace(p, part=next(free[p.date])))
            if p.part is None
            else full_name
        )
        for p, full_name, album_id in alike
    }


def _period_dir_name(period: EraPeriod) -> str | None:
    """
    Return the directory of *period*, ``None`` when it has no title.

    It starts with the first date of the period, so the periods sort in order.
    """
    return (
        f"{period.dates.partition('--')[0]} - {period.title}"
        if period.title is not None
        else None
    )


def _period_dir(periods: Sequence[EraPeriod], day: date | None) -> str | None:
    """Return the directory of the one of *periods* that *day* falls in, if titled."""
    return next(
        (
            directory
            for period in periods
            for directory in [_period_dir_name(period)]
            if day is not None and period.range[0] <= day <= period.range[1]
        ),
        None,
    )


def _first_day(spec: str | None) -> date | None:
    days = date_range(spec) if spec is not None else None
    return days[0] if days is not None else None


@dataclass(frozen=True)
class _Planner:
    """The contents of a gallery, without cycles, and what is private in it."""

    contents: Contents
    private_ids: frozenset[MemberId]
    subjects: Mapping[tuple[CollectionId, str | None], tuple[CollectionId, ...]]
    """The selections of each collection, or of one of its periods."""

    def selections_of(
        self,
        collection_id: CollectionId,
        directory: PurePath,
        *,
        period: str | None = None,
        private: bool,
    ) -> list[Shown]:
        """Show the selections of a collection, or of its *period*, in *directory*."""
        return [
            shown
            for selection_id in self.subjects.get((collection_id, period), ())
            for shown in self.selection(selection_id, directory, private=private)
        ]

    def selection(
        self,
        selection_id: CollectionId,
        parent: PurePath,
        *,
        private: bool = False,
    ) -> list[Shown]:
        """
        Show a selection in *parent*: its media, and by year its albums and events.

        What is in an event of the selection is shown inside that event only.
        """
        selection = self.contents.selections[selection_id]
        events = selection.metadata.collections
        private = private or parse_collection_name(selection.name).private
        held = self.held_by(events)
        directory = parent / selection.name
        return [
            ShownSelection(selection_id, directory, private=private),
            *self._by_year(
                directory,
                [a for a in selection.metadata.albums if a not in held],
                [cid for cid in events if cid not in held],
                private=private,
                with_selections=False,
            ),
        ]

    def held_by(self, event_ids: Iterable[CollectionId]) -> frozenset[MemberId]:
        """Return the albums and events that *event_ids* hold, directly or not."""
        return compute_held(
            event_ids,
            {cid: event.metadata for cid, event in self.contents.events.items()},
        )

    def album(
        self,
        album_id: AlbumId,
        directory: PurePath,
        *,
        private: bool,
    ) -> ShownAlbum:
        """Show an album at *directory*."""
        return ShownAlbum(
            album_id,
            directory,
            private=private or album_id in self.private_ids,
        )

    def albums_of(self, event_id: CollectionId) -> list[AlbumId]:
        """Return the albums of the gallery that an event lists itself."""
        listed = self.contents.events[event_id].metadata.albums
        return [album_id for album_id in listed if album_id in self.contents.albums]

    def is_album(self, event_id: CollectionId) -> bool:
        """
        Whether an event shows nothing that its album does not.

        A refresh made it for the album. Its directory is worth showing once it
        has a selection or a GPS track to put beside.
        """
        return (
            self.contents.events[event_id].metadata.follows_its_album
            and (event_id, None) not in self.subjects
            and not any(
                self.contents.gps_tracks.get(a) for a in self.albums_of(event_id)
            )
        )

    def event(
        self,
        event_id: CollectionId,
        parent: PurePath,
        *,
        private: bool = False,
        with_selections: bool = True,
    ) -> list[Shown]:
        """
        Show an event in *parent*: what it holds, and the events nested in it.

        One that is a single album and nothing else is shown as that album. The
        selections of the event are left out of a selection that holds it: they may
        be that one, which would then be inside itself.
        """
        event = self.contents.events[event_id]
        if self.is_album(event_id):
            return [
                self.album(
                    album_id,
                    parent / self.contents.albums[album_id],
                    private=private,
                )
                for album_id in self.albums_of(event_id)
            ]
        directory = parent / event.name
        inside = [
            cid for cid in event.metadata.collections if cid in self.contents.events
        ]
        nested = [cid for cid in inside if not self.is_album(cid)]
        names = names_inside_event(
            event.name,
            {
                album_id: self.contents.albums[album_id]
                for album_id in (
                    *self.albums_of(event_id),
                    *(a for c in inside if self.is_album(c) for a in self.albums_of(c)),
                )
            },
            (self.contents.events[cid].name for cid in dict.fromkeys(nested)),
        )
        return [
            *(
                self.album(album_id, directory / name, private=private)
                for album_id, name in names.items()
            ),
            *(
                self.selections_of(
                    event_id,
                    directory,
                    private=private or event_id in self.private_ids,
                )
                if with_selections
                else ()
            ),
            *(
                ShownGpsTrack(
                    track,
                    directory / GPS_TRACKS_DIR / track.name,
                    private=private or album_id in self.private_ids,
                )
                for album_id in names
                for track in self.contents.gps_tracks.get(album_id, ())
            ),
            *(
                shown
                for cid in nested
                for shown in self.event(
                    cid,
                    directory,
                    private=private,
                    with_selections=with_selections,
                )
            ),
        ]

    def timeline(self) -> list[Shown]:
        """Show by year the events that are in no other, and the other albums."""
        holders = compute_holders(
            {
                event_id: (*e.metadata.albums, *e.metadata.collections)
                for event_id, e in self.contents.events.items()
            },
        )
        root = PurePath(TIMELINE_DIR)
        return [
            *(
                self.album(album_id, root / name[:4] / name, private=False)
                for album_id, name in self.contents.albums.items()
                if album_id not in holders
            ),
            *(
                shown
                for event_id, event in self.contents.events.items()
                if event_id not in holders
                for year in [parse_collection_year(event.name) or UNDATED_DIR]
                for shown in self.event(event_id, root / year)
            ),
        ]

    def events_by_length(self) -> list[Shown]:
        """Show every event, nested or not, by how long it lasted."""
        return [
            shown
            for event_id, event in self.contents.events.items()
            for shown in self.event(
                event_id,
                PurePath(EVENTS_DIR, event_length_dir(event.name)),
            )
        ]

    def era(self, era: NamedCollection) -> list[Shown]:
        """Show an era's albums and events by period, or by year without one."""
        thread = era.metadata.thread
        periods = era.metadata.periods or []
        root = PurePath(
            ERAS_DIR,
            *([thread] if thread is not None else []),
            era.name,
        )
        return [
            *self._members(
                era,
                root,
                era.metadata.albums,
                era.metadata.collections,
                periods,
            ),
            *(
                shown
                for period in periods
                for directory in [_period_dir_name(period)]
                if directory is not None
                for shown in self.selections_of(
                    era.metadata.id,
                    root / directory,
                    period=period.title,
                    private=parse_collection_name(era.name).private,
                )
            ),
        ]

    def theme(self, theme: NamedCollection) -> list[Shown]:
        """
        Show by year what the filter of a theme matched.

        What is in an event of the theme is shown inside that event only.
        """
        matched = theme.metadata.matched or ThemeMatches()
        held = self.held_by(matched.collections)
        return self._members(
            theme,
            PurePath(
                THEMES_DIR,
                *theme.theme_dirs,
                theme.name,
            ),
            [a for a in matched.albums if a not in held],
            [cid for cid in matched.collections if cid not in held],
        )

    def people(self) -> list[Shown]:
        """
        Show by year the albums of each person, of each group and of its people.

        An event is shown whole when each of its albums is theirs. One of a
        refresh, kept for a single album, is left to the album.
        """
        events = {cid: event.metadata for cid, event in self.contents.events.items()}
        albums_in = {
            event_id: compute_held([event_id], events) & self.contents.albums.keys()
            for event_id, event in events.items()
            if not event.follows_its_album
        }
        return [
            shown
            for parent, albums_of in (
                (PEOPLE_DIR, self.contents.people),
                (PEOPLE_GROUPS_DIR, self.contents.people_groups),
                (PEOPLE_GROUP_MEMBERS_DIR, self.contents.people_group_members),
            )
            for name, theirs in albums_of.items()
            for whole in [
                [cid for cid, held in albums_in.items() if held and held <= theirs],
            ]
            for inside in [compute_held(whole, events)]
            for shown in self._by_year(
                parent / name,
                [a for a in self.contents.albums if a in theirs - inside],
                [cid for cid in whole if cid not in inside],
            )
        ]

    def _members(
        self,
        collection: NamedCollection,
        root: PurePath,
        albums: Sequence[AlbumId],
        events: Sequence[CollectionId],
        periods: Sequence[EraPeriod] = (),
    ) -> list[Shown]:
        """
        Show *albums* and *events* in *root*, by titled period or by year.

        The selections of the collection are beside these directories.
        """
        private = parse_collection_name(collection.name).private
        return [
            *self.selections_of(collection.metadata.id, root, private=private),
            *self._by_year(root, albums, events, periods, private=private),
        ]

    def _by_year(
        self,
        root: PurePath,
        albums: Sequence[AlbumId],
        events: Sequence[CollectionId],
        periods: Sequence[EraPeriod] = (),
        *,
        private: bool = False,
        with_selections: bool = True,
    ) -> list[Shown]:
        """Show *albums* and *events* in *root*, by titled period or by year."""
        return [
            *(
                self.album(album_id, root / group / name, private=private)
                for album_id in albums
                if album_id in self.contents.albums
                for name in [self.contents.albums[album_id]]
                for parsed in [parse_album_name(name)]
                for day in [_first_day(parsed.date if parsed is not None else None)]
                for group in [_period_dir(periods, day) or name[:4]]
            ),
            *(
                shown
                for event_id in events
                if event_id in self.contents.events
                for name in [self.contents.events[event_id].name]
                for day in [_first_day(parse_collection_name(name).date)]
                for group in [
                    _period_dir(periods, day)
                    or parse_collection_year(name)
                    or UNDATED_DIR,
                ]
                for shown in self.event(
                    event_id,
                    root / group,
                    private=private,
                    with_selections=with_selections,
                )
            ),
        ]


def _find_private_ids(contents: Contents) -> frozenset[MemberId]:
    nested = {cid: e.metadata.collections for cid, e in contents.events.items()}
    private_events = {
        reached
        for event_id, event in contents.events.items()
        if parse_collection_name(event.name).private
        for reached in reachable_collections(event_id, nested)
    }
    return frozenset(
        {
            *private_events,
            *(
                album_id
                for event_id in private_events
                if event_id in contents.events
                for album_id in contents.events[event_id].metadata.albums
            ),
            *(
                album_id
                for album_id, name in contents.albums.items()
                for parsed in [parse_album_name(name)]
                if parsed is not None and parsed.private
            ),
        },
    )


def _selections_by_subject(
    selections: Mapping[CollectionId, NamedCollection],
) -> dict[tuple[CollectionId, str | None], tuple[CollectionId, ...]]:
    subjects = {
        selection_id: (selection.metadata.of.collection, selection.metadata.of.period)
        for selection_id, selection in selections.items()
        if selection.metadata.of is not None
    }
    return {
        subject: tuple(s for s, of in subjects.items() if of == subject)
        for subject in subjects.values()
    }


def plan_layout(contents: Contents) -> Layout:
    """Return every place where what *contents* holds is shown."""
    nested = {cid: e.metadata.collections for cid, e in contents.events.items()}
    cyclic = tuple(
        event_id
        for event_id, members in nested.items()
        if any(closes_cycle(event_id, member, nested) for member in members)
    )
    private_ids = _find_private_ids(contents)
    planner = _Planner(
        replace(
            contents,
            events={k: e for k, e in contents.events.items() if k not in cyclic},
        ),
        private_ids,
        _selections_by_subject(contents.selections),
    )
    shown: list[Shown] = [
        *planner.timeline(),
        *planner.events_by_length(),
        *(s for era in contents.eras.values() for s in planner.era(era)),
        *(s for theme in contents.themes.values() for s in planner.theme(theme)),
        *planner.people(),
        *(
            s
            for selection_id in contents.selections
            for s in planner.selection(selection_id, PurePath(SELECTIONS_DIR))
        ),
    ]
    return Layout(
        albums=tuple(s for s in shown if isinstance(s, ShownAlbum)),
        selections=tuple(s for s in shown if isinstance(s, ShownSelection)),
        gps_tracks=tuple(s for s in shown if isinstance(s, ShownGpsTrack)),
        private_ids=private_ids,
        cyclic_events=cyclic,
    )
