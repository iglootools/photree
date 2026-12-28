"""
The collections an album split or merge updates: ``Runtime.plan_collections_update``.

It lives here because those commands sit below ``collection/``, or beside it, and
only the root CLI may import every command group.
"""

from collections.abc import Mapping
from functools import partial
from pathlib import Path

from photree.clihelpers.runtime import CollectionsUpdate
from photree.collection.album_replacement import (
    carry_out_album_replacement,
    plan_album_replacement,
)
from photree.foundation.ids import AlbumId


def plan_collections_update(
    gallery_dir: Path,
    replacements: Mapping[AlbumId, tuple[AlbumId, ...]],
) -> CollectionsUpdate:
    """Plan replacing album IDs in the manual collections of *gallery_dir*."""
    plan = plan_album_replacement(gallery_dir, replacements)
    return CollectionsUpdate(
        collections=tuple(collection_dir for collection_dir, _ in plan.updates),
        carry_out=partial(carry_out_album_replacement, plan),
    )
