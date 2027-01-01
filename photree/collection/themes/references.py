"""Find what the filter of a theme names and the gallery does not have."""

from collections.abc import Container, Mapping

from photree.collection.store.protocol import (
    CollectionMetadata,
    ThemeFilter,
)
from photree.collection.themes.regions import Region
from photree.foundation.ids import CollectionId, RegionId


def find_unknown_regions(
    theme: CollectionMetadata,
    regions: Mapping[RegionId, Region],
) -> tuple[RegionId, ...]:
    """Return the regions the filter of *theme* names that are not in *regions*."""
    wanted = theme.filter.regions if theme.filter is not None else []
    return tuple(region_id for region_id in wanted if region_id not in regions)


def find_unknown_eras(
    theme: CollectionMetadata,
    eras: Container[CollectionId],
) -> tuple[CollectionId, ...]:
    """Return the eras the filter of *theme* names that are not in *eras*."""
    wanted = theme.filter or ThemeFilter()
    return tuple(e for e in (*wanted.eras, *wanted.excluded_eras) if e not in eras)


def find_unknown_groups(
    theme: CollectionMetadata,
    groups: Container[str],
) -> tuple[str, ...]:
    """Return the groups the filter of *theme* names that are not in *groups*."""
    wanted = theme.filter.groups if theme.filter is not None else []
    return tuple(name for name in wanted if name not in groups)
