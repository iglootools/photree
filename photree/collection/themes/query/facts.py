"""What the conditions of a theme look at: no file is read here."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, RegionId


@dataclass(frozen=True)
class AlbumFacts:
    """What is known of the albums of a gallery, by album ID."""

    activities: Mapping[AlbumId, frozenset[Activity]] = field(default_factory=dict)
    """The activities of each album. Every album is there, even with none."""

    region_shares: Mapping[AlbumId, Mapping[RegionId, float]] = field(
        default_factory=dict,
    )
    """How much of each album is in each region. One located nowhere is left out."""
