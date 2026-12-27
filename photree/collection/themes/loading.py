"""Read what the filters of themes look at, from the files of the albums."""

from collections.abc import Mapping, Sequence
from pathlib import Path

from photree.album.bounds import load_album_boxes
from photree.collection.store.protocol import (
    CollectionMetadata,
)
from photree.collection.themes.query.facts import AlbumFacts
from photree.collection.themes.regions import (
    Region,
    compute_region_shares,
)
from photree.foundation.ids import AlbumId, RegionId
from photree.gps_track.links import load_album_activities


def load_album_facts(
    gallery_dir: Path,
    album_dirs: Mapping[AlbumId, Path],
    themes: Sequence[CollectionMetadata],
    regions: Mapping[RegionId, Region],
) -> AlbumFacts:
    """
    Return what the filters of *themes* look at in the albums at *album_dirs*.

    It is a file or more per album, so none is read when no theme has a filter,
    nor for the places when none looks for a region.
    """
    filters = [theme.filter for theme in themes if theme.filter is not None]
    if not filters:
        return AlbumFacts()
    wanted_ids = {region_id for f in filters for region_id in f.regions}
    wanted = [
        region for region_id, region in regions.items() if region_id in wanted_ids
    ]
    return AlbumFacts(
        activities=load_album_activities(gallery_dir, album_dirs),
        region_shares={
            album_id: shares
            for album_id, album_dir in (album_dirs if wanted else {}).items()
            for shares in [compute_region_shares(load_album_boxes(album_dir), wanted)]
            if shares
        },
    )
