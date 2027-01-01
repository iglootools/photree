"""
The people of a gallery, and who was in each album.

Both are the user's. The gallery's ``.photree/curated/people.yaml`` gives each
person an ID, a name and nicknames. An album's file of the same name lists the IDs
of those who were there, so that a name is written once and can be corrected.
"""

from collections import Counter
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, Field

from photree.album.id import parse_external_id
from photree.album.store.protocol import CURATED_DIR
from photree.foundation.ids import PersonId
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    load_yaml_mapping,
    validate_metadata,
)
from photree.foundation.model import PhotreeModel

PEOPLE_YAML = "people.yaml"
PERSON_ID_PREFIX = "person"


def _check_id(value: PersonId) -> PersonId:
    parse_external_id(value, PERSON_ID_PREFIX)
    return value


class Person(PhotreeModel):
    """Someone of the gallery's ``.photree/curated/people.yaml``."""

    id: Annotated[PersonId, AfterValidator(_check_id)]
    name: Annotated[str, Field(min_length=1)]
    nicknames: tuple[str, ...] = ()


def _check_unique(people: tuple[Person, ...]) -> tuple[Person, ...]:
    repeated = sorted(i for i, n in Counter(p.id for p in people).items() if n > 1)
    if repeated:
        msg = f"several people have the ID {', '.join(repeated)}"
        raise ValueError(msg)
    return people


class _People(PhotreeModel):
    people: Annotated[tuple[Person, ...], AfterValidator(_check_unique)] = ()


class _Presence(PhotreeModel):
    """An entry of an album's file: whatever else it says is the user's."""

    person: PersonId


class _AlbumPeople(PhotreeModel):
    people: tuple[_Presence, ...] = ()


def people_path(directory: Path) -> Path:
    """Return where the people of a gallery or an album are written, if they are."""
    return directory / PHOTREE_DIR / CURATED_DIR / PEOPLE_YAML


def load_people(gallery_dir: Path) -> dict[PersonId, Person]:
    """
    Return the people of the gallery by ID, in the order of the file.

    Empty without a file. Raises
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` when it cannot
    be read, or someone has no name, no valid ID or the ID of someone else.
    """
    path = people_path(gallery_dir)
    raw = load_yaml_mapping(path) or {}
    return {p.id: p for p in validate_metadata(path, _People, raw).people}


def load_album_people(album_dir: Path) -> tuple[PersonId, ...]:
    """
    Return the IDs of who was in *album_dir*, as they are written, each once.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when the
    file cannot be read, or an entry names nobody.
    """
    path = people_path(album_dir)
    raw = load_yaml_mapping(path) or {}
    entries = validate_metadata(path, _AlbumPeople, raw).people
    return tuple(dict.fromkeys(entry.person for entry in entries))
