"""Add someone to the people of a gallery, and count the albums they were in."""

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid7

from photree.album.people.register import (
    PERSON_ID_PREFIX,
    Person,
    load_album_people,
    load_people,
    name_key,
    people_path,
)
from photree.foundation.curated_text import check_curated_text, write_curated_text
from photree.foundation.external_id import format_external_id
from photree.foundation.ids import PersonId
from photree.foundation.metadata_io import load_yaml_mapping, read_or_none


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
    :class:`~photree.foundation.curated_text.CuratedLayoutError` when the file must
    be edited by hand.
    """
    wanted = {name_key(n): n for n in (name, *nicknames)}
    for known in load_people(gallery_dir).values():
        for used in (known.name, *known.nicknames):
            if name_key(used) in wanted:
                raise KnownPersonError(known, wanted[name_key(used)])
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
