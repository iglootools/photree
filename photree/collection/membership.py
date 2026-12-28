"""
Walk the graph collections form through their ``collections`` lists.

A collection never contains itself, directly or through its
sub-collections: the browsable tree nests each sub-collection inside its
parent, which a cycle would make infinite. ``collection check``, the smart
refresh and ``collection import`` all ask the same question of this graph.
"""

from collections.abc import Mapping, Sequence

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
