"""Record the suggestions of a theme the user turns down, so none comes back."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.collection.importer.resolve import (
    GalleryIndex,
    ResolutionError,
    ResolvedEntry,
    resolve_entries,
)
from photree.collection.importer.selection import SelectionEntry
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionKind,
    CollectionMetadata,
    MemberId,
    MemberType,
    ThemeSuggestions,
)
from photree.common.kebab import kebab


class DeclineErrorKind(StrEnum):
    """Why nothing can be declined for a collection."""

    NO_METADATA = auto()
    NOT_A_THEME = auto()


class DeclineError(Exception):
    """The collection has no suggestions to decline."""

    def __init__(self, kind: DeclineErrorKind, collection_dir: Path) -> None:
        """Build the error from why it is refused and the collection's path."""
        self.kind = kind
        self.collection_dir = collection_dir
        super().__init__(f"{kebab(kind)}: {collection_dir}")


@dataclass(frozen=True)
class DeclinePlan:
    """
    What declining does, worked out before anything is written.

    *updated* is the metadata to save, ``None`` when an entry cannot be declined:
    one that is not in the gallery, or a photo or video, which no theme holds.
    """

    collection_dir: Path
    declined: tuple[ResolvedEntry, ...] = ()
    errors: tuple[ResolutionError, ...] = ()
    not_allowed: tuple[ResolvedEntry, ...] = ()
    updated: CollectionMetadata | None = None


def with_declined(
    theme: CollectionMetadata,
    declined: Sequence[ResolvedEntry],
) -> CollectionMetadata:
    """Return *theme* with the *declined* members never suggested again."""
    current = theme.suggestions or ThemeSuggestions()

    def merged(
        existing: Sequence[MemberId],
        member_type: MemberType,
    ) -> list[MemberId]:
        new = [e.member_id for e in declined if e.member_type is member_type]
        return list(dict.fromkeys([*existing, *new]))

    return theme.model_copy(
        update={
            "suggestions": current.model_copy(
                update={
                    "declined_albums": merged(
                        current.declined_albums,
                        MemberType.ALBUM,
                    ),
                    "declined_collections": merged(
                        current.declined_collections,
                        MemberType.COLLECTION,
                    ),
                },
            ),
        },
    )


_SUGGESTED_TYPES = frozenset({MemberType.ALBUM, MemberType.COLLECTION})


def plan_decline(
    collection_dir: Path,
    entries: Sequence[str],
    gallery_index: Callable[[], GalleryIndex],
) -> DeclinePlan:
    """
    Find the albums and events that *entries* name, writing nothing.

    *gallery_index* returns the gallery to find them in. It is called only once
    the collection is known to be a theme. Raises :class:`DeclineError` when it
    is not one.
    """
    theme = load_collection_metadata(collection_dir)
    if theme is None:
        raise DeclineError(DeclineErrorKind.NO_METADATA, collection_dir)
    if find_collection_kind(collection_dir.resolve()) is not CollectionKind.THEME:
        raise DeclineError(DeclineErrorKind.NOT_A_THEME, collection_dir)
    resolution = resolve_entries(
        tuple(SelectionEntry(value=entry) for entry in entries),
        gallery_index(),
    )
    not_allowed = tuple(
        entry
        for entry in resolution.resolved
        if entry.member_type not in _SUGGESTED_TYPES
    )
    return DeclinePlan(
        collection_dir,
        declined=resolution.resolved,
        errors=resolution.errors,
        not_allowed=not_allowed,
        updated=(
            None
            if resolution.errors or not_allowed
            else with_declined(theme, resolution.resolved)
        ),
    )


def carry_out_decline(plan: DeclinePlan) -> None:
    """Save what *plan* declines; one that cannot be done writes nothing."""
    if plan.updated is not None:
        save_collection_metadata(plan.collection_dir, plan.updated)
