"""Normalize the names of a gallery's albums and collections."""

from pathlib import Path

from photree.album.naming import normalize_album_name
from photree.album.store.album_discovery import discover_gallery_albums
from photree.albums.renamer import RenameAction, plan_normalized_names
from photree.collection.naming import normalize_collection_name
from photree.collection.store.collection_discovery import discover_collections
from photree.foundation.gallery_metadata import resolve_name_rules
from photree.foundation.layout import COLLECTIONS_DIR


def plan_gallery_names(gallery_dir: Path) -> tuple[RenameAction, ...]:
    """
    Return the renames that normalize every name in the gallery.

    Collections are renamed along with the albums: an implicit one is matched to
    its albums by their series, so the two names must change together.
    """
    rules = resolve_name_rules(gallery_dir)
    return (
        *plan_normalized_names(
            discover_gallery_albums(gallery_dir),
            lambda d: normalize_album_name(d.name, rules),
        ),
        *plan_normalized_names(
            discover_collections(gallery_dir / COLLECTIONS_DIR),
            lambda d: normalize_collection_name(d.name, rules),
        ),
    )
