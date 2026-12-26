"""The data of the gallery's collection statistics."""

from collections.abc import Mapping
from dataclasses import dataclass

from photree.collection.store.protocol import CollectionKind


@dataclass(frozen=True)
class CollectionStatsEntry:
    """One collection's kind and the number of members of each type it references."""

    name: str
    kind: CollectionKind | None
    album_count: int
    collection_count: int
    image_count: int
    video_count: int


@dataclass(frozen=True)
class GalleryCollectionStats:
    """A gallery's collection counts: by kind, member references and per collection."""

    total: int
    by_kind: Mapping[CollectionKind | None, int]
    total_album_refs: int
    total_collection_refs: int
    total_image_refs: int
    total_video_refs: int
    collections: tuple[CollectionStatsEntry, ...]
