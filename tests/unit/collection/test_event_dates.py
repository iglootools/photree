from photree.collection.event_dates import compute_event_dates
from photree.collection.store.protocol import CollectionMetadata


def _event(
    event_id: str,
    *,
    albums: tuple[str, ...] = (),
    events: tuple[str, ...] = (),
) -> tuple[str, CollectionMetadata]:
    return event_id, CollectionMetadata(
        id=event_id,
        albums=list(albums),
        collections=list(events),
    )


class TestComputeEventDates:
    def test_covers_the_albums(self) -> None:
        events = dict([_event("trip", albums=("a", "b"))])

        assert compute_event_dates(
            events,
            {"a": "2024-07-16", "b": "2024-07-14"},
        ) == {"trip": "2024-07-14--2024-07-16"}

    def test_covers_what_nested_events_hold(self) -> None:
        events = dict(
            [
                _event("trip", albums=("a",), events=("hike",)),
                _event("hike", albums=("b",)),
            ],
        )

        assert compute_event_dates(
            events,
            {"a": "2024-07-14", "b": "2024-07-20"},
        ) == {"trip": "2024-07-14--2024-07-20", "hike": "2024-07-20"}

    def test_without_a_dated_member_there_is_no_date(self) -> None:
        events = dict(
            [_event("empty"), _event("gone", albums=("x",), events=("empty", "y"))],
        )

        assert compute_event_dates(events, {}) == {}
