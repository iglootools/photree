"""Work out the date of an era's name, and what it holds, from its periods."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from photree.collection.membership import compute_held, compute_holders
from photree.collection.store.protocol import CollectionMetadata, EraPeriod, MemberId
from photree.dates import date_range, is_open_ended
from photree.foundation.ids import AlbumId, CollectionId


@dataclass(frozen=True)
class EraMembers:
    """The albums and events of an era, or of one of its periods, by start date."""

    albums: tuple[AlbumId, ...]
    events: tuple[CollectionId, ...]


@dataclass(frozen=True)
class Timeline:
    """
    What a gallery holds that no event does, each with the day it starts.

    Albums that are in no event and events that are in no other, by ID.
    """

    albums: Mapping[AlbumId, date]
    events: Mapping[CollectionId, date]


def _start_days[I: MemberId](
    dates: Mapping[I, str],
    nested: Mapping[MemberId, object],
) -> dict[I, date]:
    """Return the first day of each of *dates* that is not *nested*, in order."""
    days = [
        (rng[0], member_id)
        for member_id, spec in dates.items()
        if member_id not in nested
        for rng in [date_range(spec)]
        if rng is not None
    ]
    return {member_id: day for day, member_id in sorted(days)}


def build_timeline(
    events: Mapping[CollectionId, CollectionMetadata],
    album_dates: Mapping[AlbumId, str],
    event_dates: Mapping[CollectionId, str],
) -> Timeline:
    """
    Return the timeline of a gallery's albums and *events*.

    *album_dates* and *event_dates* map each ID to the date of the name; an
    event without a date is in no era.
    """
    holders = compute_holders(
        {event_id: (*e.albums, *e.collections) for event_id, e in events.items()},
    )
    return Timeline(
        albums=_start_days(album_dates, holders),
        events=_start_days(event_dates, holders),
    )


def compute_era_date(periods: Sequence[EraPeriod]) -> str:
    """
    Return the date of the name of an era of *periods*, which is not empty.

    The years from the first period to the last: ``2009--2016``, ``2009`` for a
    single one, ``2009--`` for an era that still lasts.
    """
    first = min(period.range[0].year for period in periods)
    last = max(period.range[1].year for period in periods)
    if any(is_open_ended(period.dates) for period in periods):
        return f"{first:04}--"
    return f"{first:04}" if first == last else f"{first:04}--{last:04}"


def compute_period_members(period: EraPeriod, timeline: Timeline) -> EraMembers:
    """
    Return the albums and events of *timeline* that start during *period*.

    Each belongs whole to the period it starts in, whenever it ends.
    """
    first, last = period.range
    return EraMembers(
        albums=tuple(a for a, day in timeline.albums.items() if first <= day <= last),
        events=tuple(e for e, day in timeline.events.items() if first <= day <= last),
    )


def compute_era_members(
    periods: Sequence[EraPeriod],
    timeline: Timeline,
) -> EraMembers:
    """Return the albums and events of *timeline* that start during any of *periods*."""
    by_period = [
        compute_period_members(period, timeline)
        for period in sorted(periods, key=lambda p: p.range)
    ]
    return EraMembers(
        albums=tuple(a for members in by_period for a in members.albums),
        events=tuple(e for members in by_period for e in members.events),
    )


def compute_era_contents(
    eras: Mapping[CollectionId, CollectionMetadata],
    events: Mapping[CollectionId, CollectionMetadata],
    timeline: Timeline,
) -> dict[CollectionId, frozenset[MemberId]]:
    """
    Return every album and event of each of *eras*, those inside its events included.

    What is in an event is in the era of that event, whenever it starts itself.
    """
    return {
        era_id: frozenset(
            {*members.albums, *members.events, *compute_held(members.events, events)},
        )
        for era_id, era in eras.items()
        for members in [compute_era_members(era.periods or [], timeline)]
    }
