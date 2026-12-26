"""Work out what an era holds from its dates."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from photree.collection.membership import compute_holders
from photree.collection.store.protocol import CollectionMetadata, EraPeriod
from photree.dates import date_range


@dataclass(frozen=True)
class EraMembers:
    """The albums and events of an era, or of one of its periods, by start date."""

    albums: tuple[str, ...]
    events: tuple[str, ...]


@dataclass(frozen=True)
class Timeline:
    """
    What a gallery holds that no event does, each with the day it starts.

    Albums that are in no event and events that are in no other, by ID.
    """

    albums: Mapping[str, date]
    events: Mapping[str, date]


def _start_days(
    dates: Mapping[str, str],
    nested: Mapping[str, object],
) -> dict[str, date]:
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
    events: Mapping[str, CollectionMetadata],
    album_dates: Mapping[str, str],
    event_dates: Mapping[str, str],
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
