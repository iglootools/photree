"""
Update the collections that list an album when it is split or merged.

Only the manual ones: a gallery refresh fills the smart ones by itself, while a
manual one would lose the photos that left the album it lists, or keep the ID of
an album that is gone.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import CollectionMembers, CollectionMetadata
from photree.foundation.ids import AlbumId
from photree.foundation.layout import COLLECTIONS_DIR


@dataclass(frozen=True)
class AlbumReplacementPlan:
    """The collections to rewrite, each with its new metadata."""

    updates: tuple[tuple[Path, CollectionMetadata], ...]


def compute_replaced_albums(
    albums: Sequence[AlbumId],
    replacements: Mapping[AlbumId, tuple[AlbumId, ...]],
) -> list[AlbumId]:
    """Return *albums* with each ID replaced in place, listing none twice."""
    return list(
        dict.fromkeys(new for old in albums for new in replacements.get(old, (old,))),
    )


def plan_album_replacement(
    gallery_dir: Path,
    replacements: Mapping[AlbumId, tuple[AlbumId, ...]],
) -> AlbumReplacementPlan:
    """
    Find the manual collections of the gallery that list an album replaced.

    *replacements* maps an album ID to those that take its place. Raises
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` when a
    collection cannot be read: it may be one of them.
    """
    loaded = [
        (collection_dir, metadata)
        for collection_dir in discover_collections(gallery_dir / COLLECTIONS_DIR)
        if (metadata := load_collection_metadata(collection_dir)) is not None
        and metadata.members is CollectionMembers.MANUAL
    ]
    return AlbumReplacementPlan(
        tuple(
            (collection_dir, metadata.model_copy(update={"albums": albums}))
            for collection_dir, metadata in loaded
            if (albums := compute_replaced_albums(metadata.albums, replacements))
            != metadata.albums
        ),
    )


def carry_out_album_replacement(plan: AlbumReplacementPlan) -> None:
    """Write the collections of *plan*."""
    for collection_dir, metadata in plan.updates:
        save_collection_metadata(collection_dir, metadata)
