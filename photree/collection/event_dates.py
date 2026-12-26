"""Work out the dates of events from what they hold."""

from collections.abc import Mapping
from functools import cache

from photree.collection.store.protocol import CollectionMetadata
from photree.dates import compute_covering_date
from photree.foundation.ids import AlbumId, CollectionId


def compute_event_dates(
    events: Mapping[CollectionId, CollectionMetadata],
    album_dates: Mapping[AlbumId, str],
) -> dict[CollectionId, str]:
    """
    Return the date of each event of *events* that holds a dated album.

    It is the narrowest one covering the event's albums and its nested events,
    by event ID. A member that is not in the gallery does not count, and an
    event left without any has no date here. *events* must hold no membership
    cycle, and *album_dates* only real dates.
    """

    @cache
    def date_of(event_id: CollectionId) -> str | None:
        event = events[event_id]
        dates = [
            *(album_dates[a] for a in event.albums if a in album_dates),
            *(
                nested
                for cid in event.collections
                if cid in events
                for nested in [date_of(cid)]
                if nested is not None
            ),
        ]
        return compute_covering_date(dates) if dates else None

    return {
        event_id: event_date
        for event_id in events
        for event_date in [date_of(event_id)]
        if event_date is not None
    }
