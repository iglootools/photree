"""Work out which albums and events a theme's filter matches."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from photree.album.bounds import load_album_boxes
from photree.collection.membership import compute_held
from photree.collection.regions import Region, compute_region_shares, is_in_regions
from photree.collection.store.protocol import (
    CollectionMetadata,
    MemberId,
    ThemeFilter,
    ThemeMatches,
)
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, CollectionId, RegionId
from photree.gps_track.links import load_album_activities


@dataclass(frozen=True)
class AlbumFacts:
    """What the filters of themes look at in the albums of a gallery, by album ID."""

    activities: Mapping[AlbumId, frozenset[Activity]] = field(default_factory=dict)
    region_shares: Mapping[AlbumId, Mapping[RegionId, float]] = field(
        default_factory=dict,
    )
    """How much of each album is in each region. One located nowhere is left out."""


def _find_excluded(
    wanted: ThemeFilter,
    facts: AlbumFacts,
    events: Mapping[CollectionId, CollectionMetadata],
) -> frozenset[MemberId]:
    """
    Return the albums and events that the filter's excluded activities leave out.

    That is what has one, and what is in an event that has one. An event with an
    excluded album in it is left out too, since a theme shows an event whole.
    """
    unwanted = set(wanted.excluded_activities)
    if not unwanted:
        return frozenset()
    outer = [
        i for i, e in events.items() if not unwanted.isdisjoint(e.activities or ())
    ]
    left_out = {
        *outer,
        *compute_held(outer, events),
        *(i for i, found in facts.activities.items() if not unwanted.isdisjoint(found)),
    }
    return frozenset(
        {
            *left_out,
            *(i for i in events if not left_out.isdisjoint(compute_held([i], events))),
        },
    )


def _activity_lists(wanted: ThemeFilter) -> tuple[list[Activity], ...]:
    """Return the lists of which one activity each is needed."""
    return tuple(a for a in (wanted.activities, wanted.and_activities) if a)


def _album_matches(album_id: AlbumId, wanted: ThemeFilter, facts: AlbumFacts) -> bool:
    found = facts.activities.get(album_id, frozenset())
    return all(not found.isdisjoint(one_of) for one_of in _activity_lists(wanted)) and (
        not wanted.regions
        or is_in_regions(facts.region_shares.get(album_id, {}), wanted.regions)
    )


def _event_has_activity(
    event: CollectionMetadata,
    albums: Sequence[AlbumId],
    one_of: Sequence[Activity],
    facts: AlbumFacts,
) -> bool:
    """Whether *event*, or else each of the *albums* in it, has one of *one_of*."""
    return not set(event.activities or ()).isdisjoint(one_of) or (
        bool(albums)
        and all(
            not facts.activities[album_id].isdisjoint(one_of) for album_id in albums
        )
    )


def _event_matches(
    event: CollectionMetadata,
    wanted: ThemeFilter,
    facts: AlbumFacts,
    events: Mapping[CollectionId, CollectionMetadata],
) -> bool:
    held = compute_held([event.id], events)
    albums = [album_id for album_id in facts.activities if album_id in held]
    if not all(
        _event_has_activity(event, albums, one_of, facts)
        for one_of in _activity_lists(wanted)
    ):
        return False
    if not wanted.regions:
        return True
    located = [
        facts.region_shares[album_id]
        for album_id in albums
        if album_id in facts.region_shares
    ]
    inside = [shares for shares in located if is_in_regions(shares, wanted.regions)]
    return bool(located) and 2 * len(inside) >= len(located)


def compute_theme_matches(
    theme: CollectionMetadata,
    facts: AlbumFacts,
    events: Mapping[CollectionId, CollectionMetadata],
) -> ThemeMatches | None:
    """
    Return what the filter of *theme* matches, ``None`` when it has no filter.

    An album matches when it has one of the filter's activities, one of its *and*
    activities too, and is in its regions, as far as the filter has any. An event
    has its own activities, or matches when each album in it has one that is looked
    for, and is where at least half of its located albums are; the one a refresh
    keeps for an album is left to the album. What the filter excludes is then left
    out. So is what the theme lists already, and what is in an event that it lists
    or that matches: it is shown there.
    """
    wanted = theme.filter
    if wanted is None:
        return None
    if not wanted.activities and not wanted.regions:
        return ThemeMatches()
    excluded = _find_excluded(wanted, facts, events)
    listed = {*theme.albums, *theme.collections}
    shown = listed | compute_held(theme.collections, events)
    found = [
        event_id
        for event_id, event in events.items()
        if event_id not in shown | excluded
        and not event.is_automatic
        and _event_matches(event, wanted, facts, events)
    ]
    inside = compute_held(found, events)
    return ThemeMatches(
        albums=[
            album_id
            for album_id in facts.activities
            if album_id not in shown | inside | excluded
            and _album_matches(album_id, wanted, facts)
        ],
        collections=[event_id for event_id in found if event_id not in inside],
    )


def find_unknown_regions(
    theme: CollectionMetadata,
    regions: Mapping[RegionId, Region],
) -> tuple[RegionId, ...]:
    """Return the regions the filter of *theme* names that are not in *regions*."""
    wanted = theme.filter.regions if theme.filter is not None else []
    return tuple(region_id for region_id in wanted if region_id not in regions)


def load_album_facts(
    gallery_dir: Path,
    album_dirs: Mapping[AlbumId, Path],
    themes: Sequence[CollectionMetadata],
    regions: Mapping[RegionId, Region],
) -> AlbumFacts:
    """
    Return what the filters of *themes* look at in the albums at *album_dirs*.

    It is a file or more per album, so none is read when no theme has a filter,
    nor for the places when none looks for a region.
    """
    filters = [theme.filter for theme in themes if theme.filter is not None]
    if not filters:
        return AlbumFacts()
    wanted_ids = {region_id for f in filters for region_id in f.regions}
    wanted = [
        region for region_id, region in regions.items() if region_id in wanted_ids
    ]
    return AlbumFacts(
        activities=load_album_activities(gallery_dir, album_dirs),
        region_shares={
            album_id: shares
            for album_id, album_dir in (album_dirs if wanted else {}).items()
            for shares in [compute_region_shares(load_album_boxes(album_dir), wanted)]
            if shares
        },
    )
