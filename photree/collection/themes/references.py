"""Find what the filter of a theme names and the gallery does not have."""

from collections.abc import Mapping

from photree.collection.store.protocol import (
    CollectionMetadata,
)
from photree.collection.themes.regions import (
    Region,
)
from photree.foundation.ids import RegionId


def find_unknown_regions(
    theme: CollectionMetadata,
    regions: Mapping[RegionId, Region],
) -> tuple[RegionId, ...]:
    """Return the regions the filter of *theme* names that are not in *regions*."""
    wanted = theme.filter.regions if theme.filter is not None else []
    return tuple(region_id for region_id in wanted if region_id not in regions)
