"""The tables of internals.md that list the fields of the metadata files."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import get_args, get_origin

import pytest

from photree.album.store.curated import CuratedLocation, CuratedMetadata
from photree.album.store.media_metadata import MediaSourceMediaMetadata
from photree.album.store.protocol import AlbumMetadata
from photree.collection.store.protocol import CollectionMetadata
from photree.foundation.gallery_metadata import GalleryMetadata
from photree.foundation.model import PhotreeModel

_INTERNALS = Path(__file__).parents[2] / "docs" / "internals.md"


def _nested_models(annotation: object) -> Iterator[tuple[type[PhotreeModel], bool]]:
    """Yield the models in *annotation*, and whether each is an item of a list."""
    if isinstance(annotation, type) and issubclass(annotation, PhotreeModel):
        yield annotation, False
    is_list = get_origin(annotation) is list
    for argument in get_args(annotation):
        for model, in_list in _nested_models(argument):
            yield model, in_list or is_list


def _fields(model: type[PhotreeModel], prefix: str = "") -> Iterator[str]:
    """Yield the path of each field that holds a value, such as ``periods[].dates``."""
    for name, field in model.model_fields.items():
        path = f"{prefix}{field.alias or name}"
        nested = list(_nested_models(field.annotation))
        if not nested:
            yield path
        for item, in_list in nested:
            yield from _fields(item, f"{path}[]." if in_list else f"{path}.")


def _documented(heading: str) -> set[str]:
    """Return the fields in the first column of the tables under *heading*."""
    _, _, after = _INTERNALS.read_text(encoding="utf-8").partition(f"\n{heading}\n")
    section = re.split(r"^#{1,4} ", after, maxsplit=1, flags=re.MULTILINE)[0]
    return {
        field
        for row in re.findall(r"^\| (`[^|]*)\|", section, re.MULTILINE)
        for field in re.findall(r"`([^`]+)`", row)
    }


@pytest.mark.parametrize(
    ("heading", "model"),
    [
        ("#### `album.yaml`", AlbumMetadata),
        ("#### `media-ids/<media source>.yaml`", MediaSourceMediaMetadata),
        ("#### `curated/metadata.yaml`", CuratedMetadata),
        ("#### `curated/location.yaml`", CuratedLocation),
        ("#### `collection.yaml`", CollectionMetadata),
        ("#### `gallery.yaml`", GalleryMetadata),
    ],
)
def test_every_field_has_a_row(heading: str, model: type[PhotreeModel]) -> None:
    fields = set(_fields(model))
    documented = _documented(heading)

    assert fields - documented == set(), "fields with no row"
    # A list of entries may have a row of its own, beside those of their fields.
    lists = {f.partition("[]")[0] for f in fields if "[]" in f}
    assert documented - fields - lists == set(), "rows of fields that do not exist"
