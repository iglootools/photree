"""Finding media IDs shared by several albums."""

import itertools
from pathlib import Path

from photree.album.store.media_metadata import load_media_metadata
from photree.foundation.ids import MediaId


def find_duplicate_media_ids(
    albums: list[Path],
) -> dict[MediaId, list[Path]]:
    """
    Find media UUIDs that appear in more than one album.

    Returns a dict mapping each duplicated media ID to the list of album
    paths that share it. Albums without ``.photree/media-ids/`` are
    silently skipped.
    """
    pairs = [
        (uuid, album_dir)
        for album_dir in albums
        for metadata in [load_media_metadata(album_dir)]
        if metadata is not None
        for ms_meta in metadata.media_sources.values()
        for uuid in (*ms_meta.images, *ms_meta.videos)
    ]
    sorted_pairs = sorted(pairs, key=lambda t: t[0])
    grouped = {
        mid: [p for _, p in group]
        for mid, group in itertools.groupby(sorted_pairs, key=lambda t: t[0])
    }
    return {mid: paths for mid, paths in grouped.items() if len(paths) > 1}
