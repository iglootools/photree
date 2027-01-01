from photree.collection.events.dates import compute_event_dates
from photree.collection.store.protocol import CollectionMetadata
from photree.foundation.ids import AlbumId, CollectionId

_A, _B, _X = map(AlbumId, "abx")
_TRIP = CollectionId("trip")
_HIKE = CollectionId("hike")
_EMPTY = CollectionId("empty")
_GONE = CollectionId("gone")
_Y = CollectionId("y")


def _event(
    event_id: CollectionId,
    *,
    albums: tuple[AlbumId, ...] = (),
    events: tuple[CollectionId, ...] = (),
) -> tuple[CollectionId, CollectionMetadata]:
    return event_id, CollectionMetadata(
        id=event_id,
        albums=list(albums),
        collections=list(events),
    )


class TestComputeEventDates:
    def test_covers_the_albums(self) -> None:
        events = dict([_event(_TRIP, albums=(_A, _B))])

        assert compute_event_dates(
            events,
            {_A: "2024-07-16", _B: "2024-07-14"},
        ) == {_TRIP: "2024-07-14--2024-07-16"}

    def test_covers_what_nested_events_hold(self) -> None:
        events = dict(
            [
                _event(_TRIP, albums=(_A,), events=(_HIKE,)),
                _event(_HIKE, albums=(_B,)),
            ],
        )

        assert compute_event_dates(
            events,
            {_A: "2024-07-14", _B: "2024-07-20"},
        ) == {_TRIP: "2024-07-14--2024-07-20", _HIKE: "2024-07-20"}

    def test_without_a_dated_member_there_is_no_date(self) -> None:
        events = dict(
            [_event(_EMPTY), _event(_GONE, albums=(_X,), events=(_EMPTY, _Y))],
        )

        assert compute_event_dates(events, {}) == {}
