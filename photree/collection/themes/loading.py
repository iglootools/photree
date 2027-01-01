"""Read what the filters of themes look at, from the files of the albums."""

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from photree.album.bounds import load_album_boxes
from photree.album.gps_links import load_album_activities
from photree.album.people.crowd import count_people_seen
from photree.album.people.groups import PeopleGroup
from photree.album.people.register import load_album_people
from photree.collection.store.protocol import (
    CollectionMetadata,
    MemberId,
)
from photree.collection.themes.query.facts import AlbumFacts
from photree.collection.themes.regions import Region, compute_region_shares
from photree.foundation.ids import AlbumId, CollectionId, RegionId
from photree.foundation.metadata_io import read_or_none


def load_album_facts(
    gallery_dir: Path,
    album_dirs: Mapping[AlbumId, Path],
    themes: Sequence[CollectionMetadata],
    regions: Mapping[RegionId, Region],
    eras: Mapping[CollectionId, frozenset[MemberId]],
    *,
    groups: Iterable[PeopleGroup],
) -> AlbumFacts:
    """
    Return what the filters of *themes* look at in the albums at *album_dirs*.

    *eras* has the contents of each era, which are worked out from its periods.

    It is a file or more per album, so none is read when no theme has a filter,
    nor for the places or the people when none looks for them.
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
        eras=eras,
        people={
            album_id: count_people_seen(album_dir)
            for album_id, album_dir in album_dirs.items()
        }
        if any(f.people_at_least for f in filters)
        else {},
        attendance={
            album_id: frozenset(read_or_none(load_album_people, album_dir) or ())
            for album_id, album_dir in album_dirs.items()
        }
        if any(f.groups for f in filters)
        else {},
        groups={group.name: group.people for group in groups},
    )
