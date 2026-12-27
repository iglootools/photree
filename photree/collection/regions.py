"""
The regions of a gallery, which a theme can look for.

They are the user's, in the gallery's ``.photree/curated/regions.geojson``: a
polygon, or several, for each part of the world worth a theme. Rough ones do,
since an album is in a region when most of it is.
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Annotated, Literal

from pydantic import AfterValidator, Field

from photree.album.store.protocol import CURATED_DIR
from photree.common.geo import Box, Point, Polygon, compute_share_inside
from photree.foundation.ids import RegionId
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    InvalidMetadataError,
    MetadataErrorKind,
    validate_metadata,
)
from photree.foundation.model import PhotreeModel

REGIONS_GEOJSON = "regions.geojson"

_MIN_WIDTH = 0.001
"""Degrees added around a box, about 100 m: that of a single photo has no area."""

_IN_REGION = 0.5
"""The share of an album that has to be in a region."""


type _Position = Annotated[list[float], Field(min_length=2)]
type _Rings = Annotated[
    list[Annotated[list[_Position], Field(min_length=3)]],
    Field(min_length=1),
]


class _Polygon(PhotreeModel):
    type: Literal["Polygon"]
    coordinates: _Rings


class _MultiPolygon(PhotreeModel):
    type: Literal["MultiPolygon"]
    coordinates: list[_Rings]


class _Properties(PhotreeModel):
    id: Annotated[RegionId, Field(min_length=1)]
    title: str


class _Feature(PhotreeModel):
    properties: _Properties
    geometry: Annotated[_Polygon | _MultiPolygon, Field(discriminator="type")]


def _check_ids(features: list[_Feature]) -> list[_Feature]:
    ids = [f.properties.id for f in features]
    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        msg = f"several regions have the ID {', '.join(repeated)}"
        raise ValueError(msg)
    return features


class _FeatureCollection(PhotreeModel):
    type: Literal["FeatureCollection"]
    features: Annotated[list[_Feature], AfterValidator(_check_ids)]


@dataclass(frozen=True)
class Region:
    """A part of the world: its ID, by which a theme names it, and its polygons."""

    id: RegionId
    title: str
    polygons: tuple[Polygon, ...]


def _points(rings: list[list[list[float]]]) -> Polygon:
    return tuple(tuple(_point(position) for position in ring) for ring in rings)


def _point(position: list[float]) -> Point:
    # GeoJSON allows an altitude after them.
    longitude, latitude, *_ = position
    return longitude, latitude


def _region(feature: _Feature) -> Region:
    match feature.geometry:
        case _Polygon(coordinates=rings):
            polygons = (_points(rings),)
        case _MultiPolygon(coordinates=several):
            polygons = tuple(_points(rings) for rings in several)
    return Region(feature.properties.id, feature.properties.title, polygons)


def regions_path(gallery_dir: Path) -> Path:
    """Return where the regions of the gallery are written, if they are."""
    return gallery_dir / PHOTREE_DIR / CURATED_DIR / REGIONS_GEOJSON


def load_regions(gallery_dir: Path) -> dict[RegionId, Region]:
    """
    Return the regions of the gallery by ID, in the order of the file.

    Empty without a file. Raises
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` when it cannot
    be read, or holds anything but polygons that have an ID and a title.
    """
    path = regions_path(gallery_dir)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise InvalidMetadataError(
            path,
            MetadataErrorKind.UNREADABLE,
            detail=exc.strerror or type(exc).__name__,
        ) from exc
    except ValueError as exc:
        # Not UTF-8, or not JSON.
        raise InvalidMetadataError(
            path,
            MetadataErrorKind.INVALID_CONTENT,
            detail=str(exc),
        ) from exc
    features = validate_metadata(path, _FeatureCollection, raw).features
    return {region.id: region for region in map(_region, features)}


def compute_region_shares(
    boxes: Iterable[Box],
    regions: Iterable[Region],
) -> dict[RegionId, float]:
    """
    Return how much of an album is in each of *regions*, by ID, from 0 to 1.

    *boxes* are where the album was. Each counts the same, whatever its size.
    """
    wide = [box.widened(_MIN_WIDTH) for box in boxes]
    return {
        region.id: mean(compute_share_inside(box, region.polygons) for box in wide)
        for region in regions
        if wide
    }


def is_in_regions(
    shares: Mapping[RegionId, float],
    region_ids: Iterable[RegionId],
) -> bool:
    """Whether at least half of an album is in *region_ids*, taken together."""
    return sum(shares.get(region_id, 0) for region_id in region_ids) >= _IN_REGION
