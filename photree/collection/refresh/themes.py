"""Fill each theme with what its filter matches."""

from dataclasses import replace

from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.protocol import CollectionKind
from photree.collection.theme_matches import (
    compute_theme_matches,
    load_theme_activities,
)


def plan_themes(
    albums: tuple[AlbumInfo, ...],
    collections: tuple[ExistingCollection, ...],
) -> tuple[ExistingCollection, ...]:
    """Return the themes whose matches change, with the metadata to save."""
    themes = [c for c in collections if c.kind is CollectionKind.THEME]
    activities = load_theme_activities(
        {album.album_id: album.path for album in albums},
        [theme.metadata for theme in themes],
    )
    events = {
        c.metadata.id: c.metadata for c in collections if c.kind is CollectionKind.EVENT
    }
    return tuple(
        replace(theme, metadata=theme.metadata.model_copy(update={"matched": matched}))
        for theme in themes
        for matched in [compute_theme_matches(theme.metadata, activities, events)]
        if matched != theme.metadata.matched
    )
