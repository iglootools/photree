"""Tell what a theme lists by hand that its filter does not match."""

from pathlib import Path

from photree.collection.membership import compute_held
from photree.collection.refresh.scan import scan_gallery
from photree.collection.regions import load_regions
from photree.collection.settings import SettingsUpdate
from photree.collection.store.protocol import CollectionKind
from photree.collection.theme_matches import (
    compute_theme_matches,
    load_album_facts,
)
from photree.foundation.gallery_metadata import find_gallery_dir
from photree.foundation.ids import CollectionId


def find_left_out(theme_dir: Path, update: SettingsUpdate) -> tuple[Path, ...] | None:
    """
    Return what the theme listed before *update* that its filter does not match.

    An event is left out unless the theme shows it, or each album in it. An album
    or an event that is not in the gallery any more is not returned. ``None``
    when the theme is in no gallery.
    """
    gallery_dir = find_gallery_dir(theme_dir)
    if gallery_dir is None:
        return None
    gallery = scan_gallery(gallery_dir)
    albums = {album.album_id: album.path for album in gallery.albums}
    events = {
        c.metadata.id: c for c in gallery.collections if c.kind is CollectionKind.EVENT
    }
    members = {event_id: event.metadata for event_id, event in events.items()}
    wanted = update.updated.filter
    matches = compute_theme_matches(
        update.updated,
        load_album_facts(
            gallery_dir,
            albums,
            [update.updated],
            load_regions(gallery_dir) if wanted is not None and wanted.regions else {},
        ),
        members,
    )
    if matches is None:
        return ()
    shown = {
        *matches.albums,
        *matches.collections,
        *compute_held(matches.collections, members),
    }

    def is_shown(event_id: CollectionId) -> bool:
        held = compute_held([event_id], members) & albums.keys()
        return event_id in shown or (bool(held) and held <= shown)

    return (
        *(
            events[event_id].path
            for event_id in update.current.collections
            if event_id in events and not is_shown(event_id)
        ),
        *(
            albums[album_id]
            for album_id in update.current.albums
            if album_id in albums and album_id not in shown
        ),
    )
