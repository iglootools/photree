"""Fill each theme with what its filter matches, and create the categories."""

from dataclasses import replace
from pathlib import Path

from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
)
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.protocol import CATEGORY_DIRS, CollectionKind
from photree.collection.themes.loading import load_theme_activities
from photree.collection.themes.query.evaluation import compute_theme_matches
from photree.common.batch import run_until_failure
from photree.common.filechanges import make_dirs
from photree.foundation.layout import COLLECTIONS_DIR, THEMES_DIR


def plan_category_dirs(gallery_dir: Path) -> tuple[Path, ...]:
    """
    Return the directories of the theme categories the gallery lacks.

    They are there even when empty, so that the user sees the categories a theme
    can go in.
    """
    themes_dir = gallery_dir / COLLECTIONS_DIR / THEMES_DIR
    return tuple(
        themes_dir / name
        for name in CATEGORY_DIRS.values()
        if not (themes_dir / name).is_dir()
    )


def create_category_dirs(
    category_dirs: tuple[Path, ...],
) -> tuple[int, CollectionRefreshError | None]:
    """Create each directory; return how many were created, and what stopped it."""
    done, exc = run_until_failure(make_dirs, category_dirs)
    return done, (
        CollectionRefreshError(
            CollectionRefreshErrorKind.CATEGORY_NOT_CREATED,
            path=category_dirs[done],
            cause=exc,
        )
        if exc is not None
        else None
    )


def plan_themes(
    gallery_dir: Path,
    albums: tuple[AlbumInfo, ...],
    collections: tuple[ExistingCollection, ...],
) -> tuple[ExistingCollection, ...]:
    """Return the themes whose matches change, with the metadata to save."""
    themes = [c for c in collections if c.kind is CollectionKind.THEME]
    activities = load_theme_activities(
        gallery_dir,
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
