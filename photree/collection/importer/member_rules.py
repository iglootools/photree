"""
Refuse the resolved members a collection must not hold.

Two collection invariants depend on the member, not on how the entry was
written, so they are checked once the selection is resolved, before
anything is written: a non-private collection holds no private member
(private tag virality), and no member contains the collection back
(no membership cycles). ``collection check`` reports the same violations
on a collection already written; refusing them here keeps the import from
writing one.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto

from photree.collection.importer.resolve import GalleryIndex, ResolvedEntry
from photree.collection.membership import closes_cycle
from photree.collection.store.protocol import MemberId, MemberType
from photree.foundation.ids import CollectionId


class MemberRuleErrorKind(StrEnum):
    """Which collection invariant a resolved member would break."""

    PRIVATE_MEMBER = auto()
    MEMBERSHIP_CYCLE = auto()


@dataclass(frozen=True)
class MemberRuleError:
    """
    A selection entry whose member the collection must not hold.

    ``PRIVATE_MEMBER``: the member is private (a private album or
    collection, or media from a private album) and the collection is not.
    ``MEMBERSHIP_CYCLE``: the member is a collection that contains this one,
    directly or through its sub-collections, or is this collection itself.
    """

    entry: str
    kind: MemberRuleErrorKind
    member_type: MemberType
    member_id: MemberId
    date_hint: datetime | None = None


def _private_member_ids(index: GalleryIndex) -> frozenset[MemberId]:
    """Return the IDs of the private albums, their media and the private collections."""
    return frozenset(
        {
            *(
                member_id
                for album in index.albums
                if album.private
                for member_id in (album.album_id, *(m.media_id for m in album.media))
            ),
            *(col.collection_id for col in index.collections if col.private),
        },
    )


def check_member_rules(
    collection_id: CollectionId,
    resolved: tuple[ResolvedEntry, ...],
    index: GalleryIndex,
    *,
    private: bool,
) -> tuple[MemberRuleError, ...]:
    """
    Return an error for each resolved entry the collection must not hold.

    *private* is whether the collection's own name carries the
    ``[private]`` tag. Sub-collections are followed as *index* holds them.
    """
    private_ids: frozenset[MemberId] = (
        frozenset() if private else _private_member_ids(index)
    )
    sub_collections = {col.collection_id: col.collections for col in index.collections}
    return tuple(
        MemberRuleError(
            r.entry,
            kind,
            r.member_type,
            r.member_id,
            date_hint=r.date_hint,
        )
        for r in resolved
        for kind, broken in (
            (MemberRuleErrorKind.PRIVATE_MEMBER, r.member_id in private_ids),
            (
                MemberRuleErrorKind.MEMBERSHIP_CYCLE,
                r.member_type == MemberType.COLLECTION
                and closes_cycle(
                    collection_id,
                    CollectionId(r.member_id),
                    sub_collections,
                ),
            ),
        )
        if broken
    )
