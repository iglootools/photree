"""
Walk the graph collections form through their ``collections`` lists.

A collection never contains itself, directly or through its
sub-collections: the browsable tree nests each sub-collection inside its
parent, which a cycle would make infinite. ``collection check``, the smart
refresh and ``collection import`` all ask the same question of this graph.
"""

from collections.abc import Mapping, Sequence


def reachable_collections(
    start: str,
    members: Mapping[str, Sequence[str]],
) -> frozenset[str]:
    """Return *start* and every collection reachable from it through *members*."""

    def walk(frontier: frozenset[str], seen: frozenset[str]) -> frozenset[str]:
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
    collection_id: str,
    member_id: str,
    members: Mapping[str, Sequence[str]],
) -> bool:
    """
    Tell whether listing *member_id* in *collection_id* closes a membership cycle.

    It does when *member_id* already contains *collection_id*, directly or
    through its sub-collections (*members* maps each collection ID to the
    IDs it lists), or is *collection_id* itself.
    """
    return collection_id in reachable_collections(member_id, members)
