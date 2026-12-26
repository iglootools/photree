"""Statistics over the collections of a gallery."""

from collections import Counter
from pathlib import Path

from photree.collection.stats.models import CollectionStatsEntry, GalleryCollectionStats
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import load_collection_metadata
from photree.foundation.layout import COLLECTIONS_DIR


def compute_gallery_collection_stats(
    gallery_dir: Path,
) -> GalleryCollectionStats:
    """
    Count the collections of *gallery_dir* and the members they reference.

    Directories without metadata are skipped; corrupt metadata raises
    :class:`~photree.foundation.metadata_io.InvalidMetadataError`.
    """
    entries = [
        CollectionStatsEntry(
            name=col_dir.name,
            kind=find_collection_kind(col_dir),
            album_count=len(meta.albums),
            collection_count=len(meta.collections),
            image_count=len(meta.images),
            video_count=len(meta.videos),
        )
        for col_dir in discover_collections(gallery_dir / COLLECTIONS_DIR)
        for meta in [load_collection_metadata(col_dir)]
        if meta is not None
    ]

    return GalleryCollectionStats(
        total=len(entries),
        by_kind=Counter(e.kind for e in entries),
        total_album_refs=sum(e.album_count for e in entries),
        total_collection_refs=sum(e.collection_count for e in entries),
        total_image_refs=sum(e.image_count for e in entries),
        total_video_refs=sum(e.video_count for e in entries),
        collections=tuple(entries),
    )
