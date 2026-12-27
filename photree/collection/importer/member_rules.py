"""
Refuse the resolved members a collection must not hold.

These rules depend on the member, not on how the entry was written, so they are
checked once the selection is resolved, before anything is written: a collection
holds only what its kind allows, an album or an event is in one event at most,
no event contains itself, and a public selection holds no media from a private
album. ``collection check`` reports the same violations on a collection already
written; refusing them here keeps the import from writing one.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto

from photree.collection.importer.resolve import (
    GalleryIndex,
    ResolvedEntry,
    ScannedCollection,
)
from photree.collection.membership import closes_cycle, compute_holders
from photree.collection.store.protocol import (
    MEMBER_TYPES,
    CollectionKind,
    MemberId,
    MemberType,
)
from photree.foundation.ids import CollectionId, MediaId


class MemberRuleErrorKind(StrEnum):
    """Which collection invariant a resolved member would break."""

    NOT_ALLOWED = auto()
    IN_ANOTHER_EVENT = auto()
    MEMBERSHIP_CYCLE = auto()
    PRIVATE_MEDIA = auto()


@dataclass(frozen=True)
class MemberRuleError:
    """
    A selection entry whose member the collection must not hold.

    ``NOT_ALLOWED``: a collection of ``collection_kind`` holds no such member.
    ``IN_ANOTHER_EVENT``: the event ``other_event``, a folder name, lists it.
    ``MEMBERSHIP_CYCLE``: the member is an event that contains this one,
    directly or through its nested events, or is this event itself.
    ``PRIVATE_MEDIA``: the image or video is from a private album, and the
    selection is not private.
    """

    entry: str
    kind: MemberRuleErrorKind
    member_type: MemberType
    member_id: MemberId
    date_hint: datetime | None = None
    collection_kind: CollectionKind | None = None
    other_event: str | None = None


def _private_media_ids(index: GalleryIndex) -> frozenset[MediaId]:
    return frozenset(
        m.media_id for album in index.albums if album.private for m in album.media
    )


@dataclass(frozen=True)
class _Rules:
    """What the rules of one import look up."""

    collection_id: CollectionId
    kind: CollectionKind
    events: Mapping[CollectionId, ScannedCollection]
    holders: Mapping[MemberId, tuple[CollectionId, ...]]
    private_media: frozenset[MediaId]

    def allows(self, resolved: ResolvedEntry) -> bool:
        """Whether a collection of this kind may hold such a member."""
        return resolved.member_type in MEMBER_TYPES[self.kind] and (
            resolved.member_type is not MemberType.COLLECTION
            or resolved.member_id in self.events
        )

    def other_event(self, resolved: ResolvedEntry) -> str | None:
        """Return the folder name of another event that lists the member."""
        return next(
            (
                self.events[event_id].dir_name
                for event_id in self.holders.get(resolved.member_id, ())
                if event_id != self.collection_id
            ),
            None,
        )

    def broken_by(self, resolved: ResolvedEntry) -> MemberRuleErrorKind | None:
        """Return the first rule that holding the member breaks."""
        match self.kind:
            case _ if not self.allows(resolved):
                return MemberRuleErrorKind.NOT_ALLOWED
            case CollectionKind.ERA:
                # The import refuses an era: nothing is added to one by hand.
                return MemberRuleErrorKind.NOT_ALLOWED
            case CollectionKind.THEME:
                return None
            case CollectionKind.SELECTION:
                return (
                    MemberRuleErrorKind.PRIVATE_MEDIA
                    if resolved.member_id in self.private_media
                    else None
                )
            case CollectionKind.EVENT if self.other_event(resolved) is not None:
                return MemberRuleErrorKind.IN_ANOTHER_EVENT
            case CollectionKind.EVENT if closes_cycle(
                self.collection_id,
                CollectionId(resolved.member_id),
                {event_id: e.collections for event_id, e in self.events.items()},
            ):
                return MemberRuleErrorKind.MEMBERSHIP_CYCLE
            case CollectionKind.EVENT:
                return None


def check_member_rules(
    collection_id: CollectionId,
    kind: CollectionKind,
    resolved: tuple[ResolvedEntry, ...],
    index: GalleryIndex,
    *,
    private: bool,
) -> tuple[MemberRuleError, ...]:
    """
    Return an error for each resolved entry the collection must not hold.

    *kind* is the collection's, and *private* whether its own name carries the
    ``[private]`` tag. Events are followed as *index* holds them.
    """
    events = {
        col.collection_id: col
        for col in index.collections
        if col.kind is CollectionKind.EVENT
    }
    rules = _Rules(
        collection_id,
        kind,
        events,
        compute_holders(
            {
                event_id: (*event.albums, *event.collections)
                for event_id, event in events.items()
                # The next refresh removes it once its album is in another.
                if not event.automatic
            },
        ),
        frozenset() if private else _private_media_ids(index),
    )
    return tuple(
        MemberRuleError(
            r.entry,
            broken,
            r.member_type,
            r.member_id,
            date_hint=r.date_hint,
            collection_kind=kind,
            other_event=rules.other_event(r),
        )
        for r in resolved
        for broken in [rules.broken_by(r)]
        if broken is not None
    )
