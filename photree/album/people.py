"""
The people of a gallery, and who was in each album.

Both are the user's. The gallery's ``.photree/curated/people.yaml`` gives each
person an ID, a name and nicknames. An album's file of the same name lists the IDs
of those who were there, so that a name is written once and can be corrected.
"""

import json
import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated
from uuid import uuid7

from pydantic import AfterValidator, Field

from photree.album.id import format_external_id, parse_external_id
from photree.album.store.curated import check_curated_text, write_curated_text
from photree.album.store.protocol import CURATED_DIR
from photree.foundation.ids import PersonId
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    InvalidMetadataError,
    load_yaml_mapping,
    read_or_none,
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


@dataclass(frozen=True)
class PeopleIssue:
    """
    A person of the file at *path* whom the gallery does not have.

    *error* is set instead of *person* when the file cannot be read.
    """

    path: Path
    person: str = ""
    error: InvalidMetadataError | None = None


def _check_album(
    album_dir: Path,
    known: Collection[PersonId] | None,
) -> list[PeopleIssue]:
    path = people_path(album_dir)
    try:
        people = load_album_people(album_dir)
    except InvalidMetadataError as exc:
        return [PeopleIssue(path, error=exc)]
    return [
        PeopleIssue(path, p) for p in people if known is not None and p not in known
    ]


def check_people(
    gallery_dir: Path,
    album_dirs: Iterable[Path],
) -> tuple[PeopleIssue, ...]:
    """
    Find what is wrong with the people of the gallery, and of *album_dirs*.

    When the gallery's file cannot be read, nobody of an album is reported as
    unknown: that would be everyone.
    """
    try:
        known = load_people(gallery_dir)
    except InvalidMetadataError as exc:
        return (
            PeopleIssue(people_path(gallery_dir), error=exc),
            *(i for d in album_dirs for i in _check_album(d, None)),
        )
    return tuple(i for d in album_dirs for i in _check_album(d, known))


def count_people(album_dirs: Iterable[Path]) -> Mapping[PersonId, int]:
    """
    Return how many of *album_dirs* each person was in, by ID.

    An album whose file cannot be read counts for nobody: ``gallery check``
    reports it.
    """
    return Counter(
        p for d in album_dirs for p in read_or_none(load_album_people, d) or ()
    )


class KnownPersonError(ValueError):
    """A name or nickname to add that someone of the gallery has already."""

    def __init__(self, person: Person, name: str) -> None:
        """Build the error from who has it, and the name."""
        self.person = person
        self.name = name
        super().__init__(f"{person.id} is already called {name!r}")


@dataclass(frozen=True)
class PersonPlan:
    """Someone to add, and the gallery's ``people.yaml`` once they are."""

    person: Person
    text: str


def plan_person(
    gallery_dir: Path,
    name: str,
    nicknames: Sequence[str] = (),
) -> PersonPlan:
    """
    Return how to add someone called *name* to the people of the gallery.

    The entry goes at the end of the file, whose lines stay as they are. Raises
    :class:`KnownPersonError` when a name is taken, whatever its case, and
    :class:`~photree.album.store.curated.CuratedLayoutError` when the file must
    be edited by hand.
    """
    wanted = {n.casefold(): n for n in (name, *nicknames)}
    for known in load_people(gallery_dir).values():
        for used in (known.name, *known.nicknames):
            if used.casefold() in wanted:
                raise KnownPersonError(known, wanted[used.casefold()])
    person = Person(
        id=PersonId(format_external_id(PERSON_ID_PREFIX, str(uuid7()))),
        name=name,
        nicknames=tuple(dict.fromkeys(nicknames)),
    )
    path = people_path(gallery_dir)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    before = load_yaml_mapping(path) or {}
    entry = person.model_dump(mode="json", exclude_defaults=True)
    listed = before.get("people")
    wanted_content = {
        **before,
        "people": [*(listed if isinstance(listed, list) else []), entry],
    }
    return PersonPlan(
        person,
        check_curated_text(path, _with_person(text, entry), wanted_content),
    )


def _with_person(text: str, entry: Mapping[str, object]) -> str:
    """Return *text* with *entry* at the end of its ``people``, the last key."""
    started = re.sub(
        r"^people:[ \t]*\[\][ \t]*$",
        "people:",
        text if not text or text.endswith("\n") else f"{text}\n",
        flags=re.MULTILINE,
    )
    header = "" if re.search(r"^people:", started, re.MULTILINE) else "people:\n"
    dash = re.search(r"^( *)- ", started, re.MULTILINE)
    indent = dash[1] if dash is not None else ""
    # JSON is YAML: it quotes a name that YAML would read as something else.
    lines = [f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in entry.items()]
    return f"{started}{header}{indent}- " + f"\n{indent}  ".join(lines) + "\n"


def add_person(gallery_dir: Path, plan: PersonPlan) -> None:
    """Write the people of the gallery as *plan* has them."""
    write_curated_text(people_path(gallery_dir), plan.text)
