"""
The people of a gallery, and who was in each album.

Both are the user's. The gallery's ``.photree/curated/people.yaml`` gives each
person an ID, a name and nicknames. An album's file of the same name lists the IDs
of those who were there, so that a name is written once and can be corrected.
"""

from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator

from photree.album.id import parse_external_id
from photree.album.naming import check_portable_dir_name
from photree.album.store.protocol import CURATED_DIR
from photree.common.unicode import nfc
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


def is_usable_name(name: str) -> bool:
    """Whether *name* can be that of a person: ``browsable/`` has a directory of it."""
    return (
        bool(name)
        and "/" not in name
        and not name.startswith(".")
        and not check_portable_dir_name(name)
    )


def _check_name(value: str) -> str:
    if not is_usable_name(value):
        msg = f"{value!r} cannot be the name of a directory"
        raise ValueError(msg)
    return value


type DirectoryName = Annotated[str, AfterValidator(_check_name)]
"""A name that ``browsable/`` has a directory of."""


class Person(PhotreeModel):
    """Someone of the gallery's ``.photree/curated/people.yaml``."""

    id: Annotated[PersonId, AfterValidator(_check_id)]
    name: DirectoryName
    nicknames: tuple[str, ...] = ()


def name_key(name: str) -> str:
    """Return what two names share when a filesystem may take them for one."""
    return nfc(name).casefold()


def check_distinct(whom: str, what: str, values: Iterable[str]) -> None:
    """Raise :class:`ValueError` when *whom*, such as people, share a *what*."""
    repeated = sorted(v for v, n in Counter(map(name_key, values)).items() if n > 1)
    if repeated:
        msg = f"several {whom} have the {what} {', '.join(repeated)}"
        raise ValueError(msg)


def _check_unique(people: tuple[Person, ...]) -> tuple[Person, ...]:
    # An ID is in base58, whose letters differ by case.
    ids = Counter(p.id for p in people)
    if repeated := sorted(i for i, n in ids.items() if n > 1):
        msg = f"several people have the ID {', '.join(repeated)}"
        raise ValueError(msg)
    check_distinct("people", "name", (p.name for p in people))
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
    be read, someone has no usable name or valid ID, or two people share either.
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
