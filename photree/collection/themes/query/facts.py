"""What the conditions of a theme look at: no file is read here."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from photree.collection.store.protocol import MemberId
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, CollectionId, PersonId, RegionId


@dataclass(frozen=True)
class AlbumFacts:
    """What is known of the albums of a gallery, by album ID."""

    activities: Mapping[AlbumId, frozenset[Activity]] = field(default_factory=dict)
    """The activities of each album. Every album is there, even with none."""

    region_shares: Mapping[AlbumId, Mapping[RegionId, float]] = field(
        default_factory=dict,
    )
    """How much of each album is in each region. One located nowhere is left out."""

    eras: Mapping[CollectionId, frozenset[MemberId]] = field(default_factory=dict)
    """The albums and events of each era, those inside its events included."""

    people: Mapping[AlbumId, int] = field(default_factory=dict)
    """How many people were in each album, at least."""

    attendance: Mapping[AlbumId, frozenset[PersonId]] = field(default_factory=dict)
    """The people each album names."""

    groups: Mapping[str, frozenset[PersonId]] = field(default_factory=dict)
    """The people of each group, by its name."""
