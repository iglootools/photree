"""
Questions about the lists collections keep of their members.

A collection never contains itself, directly or through its sub-collections:
the browsable tree nests each event inside its parent, which a cycle would make
infinite. And an album, or an event, is in one event at most, or the timeline
would show it twice. ``collection check``, ``gallery refresh`` and
``collection import`` all ask the same questions.
"""

from collections.abc import Iterable, Mapping, Sequence

from photree.collection.store.protocol import CollectionMetadata, MemberId
from photree.foundation.ids import CollectionId


def reachable_collections(
    start: CollectionId,
    members: Mapping[CollectionId, Sequence[CollectionId]],
) -> frozenset[CollectionId]:
    """Return *start* and every collection reachable from it through *members*."""

    def walk(
        frontier: frozenset[CollectionId],
        seen: frozenset[CollectionId],
    ) -> frozenset[CollectionId]:
        new = frontier - seen
        return (
            walk(
                frozenset(sub for cid in new for sub in members.get(cid, ())),
                seen | new,
            )
            if new
            else seen
        )

    return walk(frozenset({start}), frozenset())


def compute_held(
    event_ids: Iterable[CollectionId],
    events: Mapping[CollectionId, CollectionMetadata],
) -> frozenset[MemberId]:
    """Return the albums and events that *event_ids* hold, directly or not."""
    nested = {event_id: event.collections for event_id, event in events.items()}
    return frozenset(
        member
        for event_id in event_ids
        for holder in reachable_collections(event_id, nested)
        if holder in events
        for member in (*events[holder].albums, *events[holder].collections)
    )


def closes_cycle(
    collection_id: CollectionId,
    member_id: CollectionId,
    members: Mapping[CollectionId, Sequence[CollectionId]],
) -> bool:
    """
    Tell whether listing *member_id* in *collection_id* closes a membership cycle.

    It does when *member_id* already contains *collection_id*, directly or
    through its sub-collections (*members* maps each collection ID to the
    IDs it lists), or is *collection_id* itself.
    """
    return collection_id in reachable_collections(member_id, members)


def compute_holders(
    members: Mapping[CollectionId, Sequence[MemberId]],
) -> dict[MemberId, tuple[CollectionId, ...]]:
    """
    Map each member to the collections that list it, in the order of *members*.

    *members* maps each collection ID to the IDs it lists. A collection that
    lists a member twice holds it once.
    """
    pairs = [
        (member_id, collection_id)
        for collection_id, member_ids in members.items()
        for member_id in dict.fromkeys(member_ids)
    ]
    holders: dict[MemberId, list[CollectionId]] = {
        member_id: [] for member_id, _ in pairs
    }
    for member_id, collection_id in pairs:
        holders[member_id].append(collection_id)
    return {member_id: tuple(ids) for member_id, ids in holders.items()}
