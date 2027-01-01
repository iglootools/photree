"""
Update the events and selections that list an album when it is split or merged.

One would otherwise lose the photos that left the album it lists, or keep
the ID of an album that is gone.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import accumulate
from pathlib import Path

from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import CollectionKind, CollectionMetadata
from photree.foundation.ids import AlbumId
from photree.foundation.layout import COLLECTIONS_DIR


@dataclass(frozen=True)
class AlbumReplacementPlan:
    """The events and selections to rewrite, each with its new metadata."""

    updates: tuple[tuple[Path, CollectionMetadata], ...]


def compute_replaced_albums(
    albums: Sequence[AlbumId],
    replacements: Mapping[AlbumId, tuple[AlbumId, ...]],
) -> list[AlbumId]:
    """Return *albums* with each ID replaced in place, listing none twice."""
    return list(
        dict.fromkeys(new for old in albums for new in replacements.get(old, (old,))),
    )


def compute_replaced_lists(
    lists: Sequence[Sequence[AlbumId]],
    replacements: Mapping[AlbumId, tuple[AlbumId, ...]],
) -> list[list[AlbumId]]:
    """
    Return each of *lists* with its album IDs replaced.

    An album is in one event at most, so when albums of several events are
    merged, the first list keeps the merged album and the others lose it.
    """
    replaced = [compute_replaced_albums(albums, replacements) for albums in lists]
    new = {album for albums in replacements.values() for album in albums}
    seen = accumulate(
        (new.intersection(albums) for albums in replaced),
        set.union,
        initial=set[AlbumId](),
    )
    return [
        [album for album in albums if album not in earlier]
        for albums, earlier in zip(replaced, seen, strict=False)
    ]


def plan_album_replacement(
    gallery_dir: Path,
    replacements: Mapping[AlbumId, tuple[AlbumId, ...]],
) -> AlbumReplacementPlan:
    """
    Find the events and selections of the gallery that list an album replaced.

    An era and a theme list albums too, but the refresh that follows works them out
    again.

    *replacements* maps an album ID to those that take its place. Raises
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` when a
    collection cannot be read: it may be one of them.
    """
    loaded = [
        (collection_dir, find_collection_kind(collection_dir.resolve()), metadata)
        for collection_dir in discover_collections(gallery_dir / COLLECTIONS_DIR)
        if (metadata := load_collection_metadata(collection_dir)) is not None
    ]
    events = [(d, m) for d, kind, m in loaded if kind is CollectionKind.EVENT]
    # An album may be in any number of selections, so each is replaced on its own.
    selections = [(d, m) for d, kind, m in loaded if kind is CollectionKind.SELECTION]
    replaced = [
        *compute_replaced_lists([m.albums for _, m in events], replacements),
        *(compute_replaced_albums(m.albums, replacements) for _, m in selections),
    ]
    return AlbumReplacementPlan(
        tuple(
            (collection_dir, metadata.model_copy(update={"albums": albums}))
            for (collection_dir, metadata), albums in zip(
                [*events, *selections],
                replaced,
                strict=True,
            )
            if albums != metadata.albums
        ),
    )


def carry_out_album_replacement(plan: AlbumReplacementPlan) -> None:
    """Write the collections of *plan*."""
    for collection_dir, metadata in plan.updates:
        save_collection_metadata(collection_dir, metadata)
