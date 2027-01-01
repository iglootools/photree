"""
Where an album was: the box around its located photos and videos.

A refresh works it out from the EXIF cache and saves it in ``.photree/cache/``, so
that asking where every album of a gallery was reads one short file each. When
the user wrote where the album was, in ``curated/location.yaml``, that is used in
its place.
"""

from collections.abc import Sequence
from pathlib import Path

from pydantic import Field

from photree.album.derived.exif_cache.summary import load_positions
from photree.album.store.curated import load_curated_boxes
from photree.common.exif import GpsPosition
from photree.common.geo import Box, unwrap_longitudes, wrap_longitude
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    load_yaml_mapping,
    read_or_none,
    validate_metadata,
    write_yaml,
)
from photree.foundation.model import PhotreeModel

BOUNDS_YAML = "cache/bounds.yaml"

_LEFT_OUT = 0.05
"""The share of the positions left out at each end, so that few wrong ones do."""


class AlbumBounds(PhotreeModel):
    """The box around the located files of an album, ``None`` when it has none."""

    south: float | None = Field(default=None, description="Lowest latitude.")
    west: float | None = Field(default=None, description="First longitude.")
    north: float | None = Field(default=None, description="Highest latitude.")
    east: float | None = Field(default=None, description="Last longitude.")

    def as_box(self) -> Box | None:
        """Return the box, if there is one."""
        match (self.south, self.west, self.north, self.east):
            case (float(south), float(west), float(north), float(east)):
                return Box(south, west, north, east)
            case _:
                return None


def bounds_path(album_dir: Path) -> Path:
    """Return where the box of *album_dir* is saved."""
    return album_dir / PHOTREE_DIR / BOUNDS_YAML


def _middle(values: Sequence[float]) -> tuple[float, float]:
    """Return the lowest and highest of *values* but for a few at each end."""
    ordered = sorted(values)
    skipped = int(len(ordered) * _LEFT_OUT)
    return ordered[skipped], ordered[-1 - skipped]


def compute_bounds(positions: Sequence[GpsPosition]) -> AlbumBounds:
    """
    Return the box around *positions*.

    One position in twenty is left out at each end of both axes: a phone that has
    just been switched on may believe that it is still elsewhere.
    """
    if not positions:
        return AlbumBounds()
    south, north = _middle([p.latitude for p in positions])
    west, east = _middle(unwrap_longitudes([p.longitude for p in positions]))
    return AlbumBounds(
        south=south,
        west=wrap_longitude(west),
        north=north,
        east=wrap_longitude(east),
    )


def _load_bounds(album_dir: Path) -> AlbumBounds | None:
    path = bounds_path(album_dir)
    raw = load_yaml_mapping(path)
    return validate_metadata(path, AlbumBounds, raw) if raw is not None else None


def refresh_bounds(album_dir: Path, *, exif_changed: bool) -> None:
    """Save the box of *album_dir*, unless it is there and its EXIF did not change."""
    current = read_or_none(_load_bounds, album_dir)
    if current is not None and not exif_changed:
        return
    bounds = compute_bounds(load_positions(album_dir))
    if bounds != current:
        bounds_path(album_dir).parent.mkdir(parents=True, exist_ok=True)
        write_yaml(
            bounds_path(album_dir),
            bounds.model_dump(by_alias=True, mode="json"),
            derived=True,
        )


def load_album_boxes(album_dir: Path) -> tuple[Box, ...]:
    """
    Return where *album_dir* was: the places the user wrote, or that of its files.

    Empty when neither is known, or cannot be read: a check reports the first,
    and a refresh rebuilds the second.
    """
    curated = read_or_none(load_curated_boxes, album_dir) or ()
    bounds = read_or_none(_load_bounds, album_dir) if not curated else None
    box = bounds.as_box() if bounds is not None else None
    return curated or ((box,) if box is not None else ())
