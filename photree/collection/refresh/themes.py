"""Fill each theme with what its filter matches, and create the categories."""

from dataclasses import dataclass, replace
from pathlib import Path

from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
)
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.protocol import CATEGORY_DIRS, CollectionKind
from photree.collection.themes.loading import load_album_facts
from photree.collection.themes.query.evaluation import compute_theme_matches
from photree.collection.themes.references import find_unknown_regions
from photree.collection.themes.regions import Region, load_regions
from photree.common.batch import run_until_failure
from photree.common.filechanges import make_dirs
from photree.foundation.ids import RegionId
from photree.foundation.layout import COLLECTIONS_DIR, THEMES_DIR
from photree.foundation.metadata_io import InvalidMetadataError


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


@dataclass(frozen=True)
class ThemesPlan:
    """The themes whose matches change, with the metadata to save."""

    updates: tuple[ExistingCollection, ...]


def _load_regions(
    gallery_dir: Path,
    themes: list[ExistingCollection],
) -> dict[RegionId, Region] | CollectionRefreshError:
    """Return the regions, when a theme looks for one, or why they cannot be read."""
    if not any(t.metadata.filter and t.metadata.filter.regions for t in themes):
        return {}
    try:
        return load_regions(gallery_dir)
    except InvalidMetadataError as exc:
        return CollectionRefreshError(
            CollectionRefreshErrorKind.UNREADABLE_REGIONS,
            path=exc.path,
            metadata_error=exc,
        )


def plan_themes(
    gallery_dir: Path,
    albums: tuple[AlbumInfo, ...],
    collections: tuple[ExistingCollection, ...],
) -> ThemesPlan | tuple[CollectionRefreshError, ...]:
    """
    Plan what each theme lists.

    Returns the errors instead when a theme looks for a region that the gallery
    does not have, or that cannot be read: the theme would be emptied.
    """
    themes = [c for c in collections if c.kind is CollectionKind.THEME]
    regions = _load_regions(gallery_dir, themes)
    if isinstance(regions, CollectionRefreshError):
        return (regions,)
    if unknown := tuple(
        CollectionRefreshError(
            CollectionRefreshErrorKind.UNKNOWN_REGION,
            path=theme.path,
            name=region_id,
        )
        for theme in themes
        for region_id in find_unknown_regions(theme.metadata, regions)
    ):
        return unknown
    facts = load_album_facts(
        gallery_dir,
        {album.album_id: album.path for album in albums},
        [theme.metadata for theme in themes],
        regions,
    )
    events = {
        c.metadata.id: c.metadata for c in collections if c.kind is CollectionKind.EVENT
    }
    return ThemesPlan(
        tuple(
            replace(
                theme,
                metadata=theme.metadata.model_copy(update={"matched": matched}),
            )
            for theme in themes
            for matched in [compute_theme_matches(theme.metadata, facts, events)]
            if matched != theme.metadata.matched
        ),
    )
