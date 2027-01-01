"""
Add a group of people to a gallery, and add or remove the people of one.

The groups are the user's, in ``people-groups.yaml``: its lines are edited as text,
so that the comments stay. Someone added is written as an ID, with their name in a
comment beside it.
"""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

from photree.album.people.groups import (
    DEFAULT_AT_LEAST,
    PeopleGroup,
    load_people_groups,
    people_groups_path,
)
from photree.album.people.register import Person, load_people, name_key
from photree.album.store.curated import (
    CuratedLayoutError,
    check_curated_text,
)
from photree.foundation.ids import PersonId
from photree.foundation.metadata_io import load_yaml_mapping


class WhoError(ValueError):
    """An ID, a name or a nickname that is not that of exactly one person."""

    def __init__(self, wanted: str, matches: Sequence[Person]) -> None:
        """Build the error from what was given, and who it could be."""
        self.wanted = wanted
        self.matches = tuple(matches)
        super().__init__(f"{wanted!r} is {len(self.matches)} people")


class KnownGroupError(ValueError):
    """A group to add whose name another one has."""

    def __init__(self, group: PeopleGroup) -> None:
        """Build the error from the group that has the name."""
        self.group = group
        super().__init__(f"there is a group {group.name!r} already")


class UnknownGroupError(ValueError):
    """A group the gallery does not have."""

    def __init__(self, name: str) -> None:
        """Build the error from the name given."""
        self.name = name
        super().__init__(f"there is no group {name!r}")


class GroupTooSmallError(ValueError):
    """A group that would have fewer people than its albums need."""

    def __init__(self, name: str, size: int, at_least: int) -> None:
        """Build the error from the group and its two numbers."""
        self.name = name
        self.size = size
        self.at_least = at_least
        super().__init__(f"{name!r} would have {size} people, under {at_least}")


@dataclass(frozen=True)
class GroupPlan:
    """A group as it will be, who joins or leaves it, and the file once written."""

    group: PeopleGroup
    changed: tuple[Person, ...]
    text: str


def find_people(
    people: Mapping[PersonId, Person],
    wanted: Sequence[str],
) -> tuple[Person, ...]:
    """
    Return who each of *wanted* is, by ID, name or nickname, each person once.

    The case of a name does not matter, and a name goes before a nickname. Raises
    :class:`WhoError` for one that nobody has, or several people.
    """
    return tuple(dict.fromkeys(_find_person(people, who) for who in wanted))


def _find_person(people: Mapping[PersonId, Person], who: str) -> Person:
    by_id = people.get(PersonId(who))
    if by_id is not None:
        return by_id
    key = name_key(who)
    named = [p for p in people.values() if name_key(p.name) == key]
    matches = named or [
        p for p in people.values() if key in {name_key(n) for n in p.nicknames}
    ]
    match matches:
        case [person]:
            return person
        case _:
            raise WhoError(who, matches)


def plan_group(
    gallery_dir: Path,
    name: str,
    wanted: Sequence[str],
    at_least: int = DEFAULT_AT_LEAST,
) -> GroupPlan:
    """
    Return how to add a group called *name*, of the people *wanted*.

    It goes at the end of the file. Raises :class:`WhoError`,
    :class:`KnownGroupError`, :class:`GroupTooSmallError`, or
    :class:`~photree.album.store.curated.CuratedLayoutError` when the file must be
    edited by hand.
    """
    known = _find_group(load_people_groups(gallery_dir), name)
    if known is not None:
        raise KnownGroupError(known)
    people = find_people(load_people(gallery_dir), wanted)
    group = _sized_group(name, [p.id for p in people], at_least)
    path = people_groups_path(gallery_dir)
    before = load_yaml_mapping(path) or {}
    listed = before.get("groups")
    size = {} if at_least == DEFAULT_AT_LEAST else {"at-least": at_least}
    entry = {"name": name, **size, "people": [p.id for p in people]}
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = [
        f"- name: {json.dumps(name, ensure_ascii=False)}\n",
        *(f"  {key}: {value}\n" for key, value in size.items()),
        "  people:\n",
        *(f"  {_person_line(p)}" for p in people),
    ]
    updated = _with_group(text, lines, has_groups=bool(listed))
    after = {**before, "groups": [*(listed if isinstance(listed, list) else []), entry]}
    return GroupPlan(group, people, check_curated_text(path, updated, after))


def _with_group(text: str, lines: Sequence[str], *, has_groups: bool) -> str:
    """Return *text* with the group of *lines* after the others."""
    started = text if not text or text.endswith("\n") else f"{text}\n"
    if has_groups:
        indent = _indent_of(_groups_node(started))
        return started + "".join(f"{indent}{line}" for line in lines)
    opened, found = re.subn(
        r"^groups:[ \t]*\[\]",
        "groups:",
        started,
        count=1,
        flags=re.MULTILINE,
    )
    return "".join([opened, *([] if found else ["groups:\n"]), *lines])


def plan_group_addition(
    gallery_dir: Path,
    name: str,
    wanted: Sequence[str],
) -> GroupPlan:
    """
    Return how to add the people *wanted* to the group *name*, after the others.

    Those it has already are left as they are. Raises :class:`UnknownGroupError`,
    and what :func:`plan_group` does.
    """

    def add(
        group: PeopleGroup,
        people: tuple[Person, ...],
    ) -> tuple[Person, ...]:
        return tuple(p for p in people if p.id not in group.people)

    return _plan_edit(gallery_dir, name, wanted, pick=add, edit=_with_people)


def plan_group_removal(
    gallery_dir: Path,
    name: str,
    wanted: Sequence[str],
) -> GroupPlan:
    """
    Return how to take the people *wanted* out of the group *name*.

    Those it does not have are passed over. Raises what
    :func:`plan_group_addition` does.
    """

    def remove(
        group: PeopleGroup,
        people: tuple[Person, ...],
    ) -> tuple[Person, ...]:
        return tuple(p for p in people if p.id in group.people)

    return _plan_edit(gallery_dir, name, wanted, pick=remove, edit=_without_people)


def _plan_edit(
    gallery_dir: Path,
    name: str,
    wanted: Sequence[str],
    *,
    pick: Callable[[PeopleGroup, tuple[Person, ...]], tuple[Person, ...]],
    edit: Callable[[str, yaml.SequenceNode, Sequence[Person]], str | None],
) -> GroupPlan:
    groups = load_people_groups(gallery_dir)
    group = _find_group(groups, name)
    if group is None:
        raise UnknownGroupError(name)
    changed = pick(group, find_people(load_people(gallery_dir), wanted))
    path = people_groups_path(gallery_dir)
    text = path.read_text(encoding="utf-8")
    if not changed:
        return GroupPlan(group, (), text)
    before = load_yaml_mapping(path) or {}
    at = groups.index(group)
    entries = [dict(e) for e in _listed(before, "groups") if isinstance(e, dict)]
    ids = [str(i) for i in _listed(entries[at], "people")]
    gone = {p.id for p in changed if p.id in ids}
    left = [i for i in ids if i not in gone] + [
        p.id for p in changed if p.id not in gone
    ]
    resized = _sized_group(group.name, left, group.at_least)
    entries[at]["people"] = left
    updated = edit(text, _people_node(text, at), changed)
    if updated is None:
        raise CuratedLayoutError(path)
    return GroupPlan(
        resized,
        changed,
        check_curated_text(path, updated, {**before, "groups": entries}),
    )


def _listed(content: Mapping[str, object], key: str) -> list[object]:
    value = content.get(key)
    return [*value] if isinstance(value, list) else []


def _find_group(groups: Sequence[PeopleGroup], name: str) -> PeopleGroup | None:
    return next((g for g in groups if name_key(g.name) == name_key(name)), None)


def _sized_group(name: str, people: Sequence[str], at_least: int) -> PeopleGroup:
    """Return the group, or raise :class:`GroupTooSmallError`."""
    members = frozenset(PersonId(p) for p in people)
    if len(members) < at_least:
        raise GroupTooSmallError(name, len(members), at_least)
    return PeopleGroup(name=name, at_least=at_least, people=members)


def _list_node(mapping: yaml.Node | None, key: str) -> yaml.SequenceNode:
    """Return the list *key* of *mapping*, which the file was read as having."""
    pairs = mapping.value if isinstance(mapping, yaml.MappingNode) else []
    for name, value in pairs:
        if name.value == key and isinstance(value, yaml.SequenceNode):
            return value
    msg = f"no list {key!r}"
    raise TypeError(msg)


def _groups_node(text: str) -> yaml.SequenceNode:
    return _list_node(yaml.compose(text), "groups")


def _people_node(text: str, at: int) -> yaml.SequenceNode:
    return _list_node(_groups_node(text).value[at], "people")


def _indent_of(node: yaml.SequenceNode) -> str:
    """Return the spaces before the entries of *node*."""
    mark = node.start_mark
    return "".ljust(mark.column if mark is not None else 0)


def _person_line(person: Person) -> str:
    return f"- {person.id}  # {person.name}\n"


def _with_people(
    text: str,
    node: yaml.SequenceNode,
    people: Sequence[Person],
) -> str | None:
    """Return *text* with *people* after those of *node*, if one is on each line."""
    if node.flow_style:
        return None
    started = text if text.endswith("\n") else f"{text}\n"
    lines = started.splitlines(keepends=True)
    after = node.value[-1].end_mark.line + 1
    indent = _indent_of(node)
    added = [f"{indent}{_person_line(p)}" for p in people]
    return "".join([*lines[:after], *added, *lines[after:]])


def _without_people(
    text: str,
    node: yaml.SequenceNode,
    people: Sequence[Person],
) -> str | None:
    """Return *text* without the lines of *people*, if one is on each line."""
    if node.flow_style:
        return None
    ids = {p.id for p in people}
    gone = {item.start_mark.line for item in node.value if item.value in ids}
    lines = text.splitlines(keepends=True)
    return "".join(line for n, line in enumerate(lines) if n not in gone)
