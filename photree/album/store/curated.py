"""
The files a person wrote about an album, in its ``.photree/curated/``.

Nothing can rebuild one, so a command that replaces or deletes an album's
``.photree/`` carries over every file of the directory, or refuses. It never
lists them by name: a new kind of curated file is kept with no change here.
photree reads four things here: the kind of an album, its activities and its
places, for the themes, and its links to GPS tracks. It writes the first two when
told to, and the links when an import is given recordings. Who was there is read
in :mod:`photree.album.people.register`.
They are handled as bytes, since a rewrite would lose the comments of a file
edited by hand.
"""

import json
import re
from collections.abc import Mapping, Sequence
from enum import StrEnum, auto
from pathlib import Path

import yaml
from pydantic import Field

from photree.album.store.protocol import CURATED_DIR
from photree.common.filechanges import make_dirs, replacing
from photree.common.fs import is_system_file
from photree.common.geo import Box
from photree.common.replacement import replaced_file
from photree.foundation.activity import Activity
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    InvalidMetadataError,
    load_yaml_mapping,
    validate_metadata,
)
from photree.foundation.model import PhotreeModel

ACTIVITIES_YAML = "activities.yaml"
METADATA_YAML = "metadata.yaml"
LOCATION_YAML = "location.yaml"


class AlbumKind(StrEnum):
    """What an album is of, as the user says."""

    EVENT = auto()
    """Something that happened."""

    MISCELLANEOUS = auto()
    """Pictures kept together because none was worth an album: no event, no trip."""


class CuratedMetadata(PhotreeModel):
    """What ``.photree/curated/metadata.yaml`` says about an album as a whole."""

    kind: AlbumKind | None = Field(
        default=None,
        description=(
            "`event` for something that happened, which is the default, or "
            "`miscellaneous` for pictures only kept together."
        ),
    )


def curated_metadata_path(album_dir: Path) -> Path:
    """Return where the kind of *album_dir* is written, if it is."""
    return album_dir / PHOTREE_DIR / CURATED_DIR / METADATA_YAML


def load_curated_metadata(album_dir: Path) -> CuratedMetadata:
    """
    Read what the user says of *album_dir* as a whole, empty without a file.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when the
    file cannot be read, or has an unknown kind.
    """
    path = curated_metadata_path(album_dir)
    raw = load_yaml_mapping(path)
    return (
        validate_metadata(path, CuratedMetadata, raw)
        if raw is not None
        else CuratedMetadata()
    )


class CuratedArea(PhotreeModel):
    """One of the places in ``.photree/curated/location.yaml``, as a box."""

    south: float
    west: float
    north: float
    east: float


class CuratedLocation(PhotreeModel):
    """What photree reads of ``.photree/curated/location.yaml``."""

    areas: list[CuratedArea] = Field(default_factory=list)


def location_path(album_dir: Path) -> Path:
    """Return where the places of *album_dir* are written, if they are."""
    return album_dir / PHOTREE_DIR / CURATED_DIR / LOCATION_YAML


def load_curated_boxes(album_dir: Path) -> tuple[Box, ...]:
    """
    Return the places the user wrote for *album_dir*, as boxes.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when the
    file cannot be read, or an area is no box.
    """
    path = location_path(album_dir)
    raw = load_yaml_mapping(path)
    location = validate_metadata(path, CuratedLocation, raw or {})
    return tuple(Box(a.south, a.west, a.north, a.east) for a in location.areas)


def find_curated_problems(album_dir: Path) -> tuple[InvalidMetadataError, ...]:
    """Return why the kind or the places of *album_dir* cannot be read, if so."""
    problems = []
    for load in (load_curated_metadata, load_curated_boxes):
        try:
            load(album_dir)
        except InvalidMetadataError as exc:
            problems.append(exc)
    return tuple(problems)


def activities_path(album_dir: Path) -> Path:
    """Return where the activities of *album_dir* are written, if they are."""
    return album_dir / PHOTREE_DIR / CURATED_DIR / ACTIVITIES_YAML


def parse_activity_types(activities: dict[str, object]) -> frozenset[Activity]:
    """Return the ``type`` of each entry of the ``activities`` list."""
    entries = activities.get("activities")
    return (
        frozenset(
            Activity(str(entry["type"]))
            for entry in entries
            if isinstance(entry, dict) and "type" in entry
        )
        if isinstance(entries, list)
        else frozenset()
    )


class CuratedLayoutError(ValueError):
    """A curated file that cannot be changed without rewriting it."""

    def __init__(self, path: Path) -> None:
        """Build the error from the path of the file."""
        self.path = path
        super().__init__(f"{path} is laid out in a way photree cannot change")


def _with_entries(text: str, key: str, field: str, values: Sequence[str]) -> str:
    """Return *text* with an entry for each of *values*, its other lines as they are."""
    line = re.compile(
        rf"^{re.escape(key)}:[ \t]*(\[\])?[ \t]*(#.*)?$\n?",
        re.MULTILINE,
    ).search(text)
    rest = text[line.end() :] if line is not None else ""
    indent = rest[: len(rest) - len(rest.lstrip(" "))] if line is not None else ""
    entries = "".join(
        f"{indent if rest.lstrip().startswith('-') else ''}- {field}: {json.dumps(v)}\n"
        for v in values
    )
    before = text[: line.start()] if line is not None else text
    separator = "\n" if before and not before.endswith("\n") else ""
    header = (
        f"{line[0].rstrip()}\n" if line is not None and line[1] is None else f"{key}:\n"
    )
    return f"{before}{separator}{header}{entries}{rest}"


def check_curated_text(path: Path, text: str, wanted: Mapping[str, object]) -> str:
    """
    Return *text*, the new content of *path*, when it says what is *wanted*.

    The lines of the user are edited as text, to keep their comments, so an
    unusual layout can defeat the edit: it raises :class:`CuratedLayoutError`.
    """
    try:
        after = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise CuratedLayoutError(path) from exc
    if after != wanted:
        raise CuratedLayoutError(path)
    return text


def write_curated_text(path: Path, text: str) -> None:
    """Write *text* to the curated file at *path*, so that the command can undo it."""
    make_dirs(path.parent)
    with replacing(path), replaced_file(path) as f:
        f.write(text.encode())


def plan_entries(
    album_dir: Path,
    key: str,
    field: str,
    values: Sequence[str],
) -> str | None:
    """
    Return the ``activities.yaml`` of *album_dir* once *values* are added.

    Each that no entry of the list *key* has as its *field* gets an entry. Lines
    are added and none is changed; ``None`` when nothing is missing. Raises
    :class:`CuratedLayoutError` when the file is laid out so that they cannot be.
    """
    path = activities_path(album_dir)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    before = (load_yaml_mapping(path) if text else None) or {}
    existing = before.get(key) or []
    listed = existing if isinstance(existing, list) else []
    known = {str(e[field]) for e in listed if isinstance(e, dict) and field in e}
    missing = [v for v in dict.fromkeys(values) if v not in known]
    if not missing:
        return None
    updated = _with_entries(text, key, field, missing)
    wanted = {**before, key: [*({field: v} for v in missing), *listed]}
    return check_curated_text(path, updated, wanted)


def add_entries(album_dir: Path, key: str, field: str, values: Sequence[str]) -> None:
    """Add to ``activities.yaml`` what :func:`plan_entries` says it lacks."""
    updated = plan_entries(album_dir, key, field, values)
    if updated is not None:
        write_curated_text(activities_path(album_dir), updated)


def add_activities(album_dir: Path, types: Sequence[Activity]) -> None:
    """Add an entry for each of *types* the activities of *album_dir* lack."""
    add_entries(album_dir, "activities", "type", types)


def _entry_nodes(text: str, key: str) -> list[yaml.Node]:
    root = yaml.compose(text)
    return next(
        (
            value.value
            for name, value in (root.value if root is not None else ())
            if name.value == key and isinstance(value, yaml.SequenceNode)
        ),
        [],
    )


def _entry_lines(text: str, key: str) -> list[range]:
    """
    Return the lines each entry of the list *key* is on, by number.

    The comments and blank lines after an entry are left out: they may be about
    the next one.
    """
    lines = text.splitlines()
    nodes = _entry_nodes(text, key)
    # A node may end where the next token starts, past the comments between them.
    starts = [node.start_mark.line for node in nodes]
    ends = [node.end_mark.line + (node.end_mark.column > 0) for node in nodes]
    limits = [*starts[1:], len(lines)]
    return [
        range(start, _end_of_content(lines, start, min(end, limit)))
        for start, end, limit in zip(starts, ends, limits, strict=False)
    ]


def _end_of_content(lines: Sequence[str], start: int, end: int) -> int:
    """Return *end* without the comments and blank lines before it."""
    return next(
        (
            n + 1
            for n in range(end - 1, start, -1)
            if lines[n].strip() and not lines[n].lstrip().startswith("#")
        ),
        start + 1,
    )


def plan_activities_removal(album_dir: Path, types: Sequence[Activity]) -> str | None:
    """
    Return the ``activities.yaml`` of *album_dir* without the entries of *types*.

    The other lines stay as they are; ``None`` when it has none of *types*.
    Raises :class:`CuratedLayoutError` when the entries are not on lines of their
    own.
    """
    path = activities_path(album_dir)
    before = load_yaml_mapping(path) or {}
    listed = before.get("activities")
    entries = listed if isinstance(listed, list) else []
    removed = [isinstance(e, dict) and e.get("type") in types for e in entries]
    if not any(removed):
        return None
    text = path.read_text(encoding="utf-8")
    lines = _entry_lines(text, "activities")
    gone = {
        n
        for entry, is_removed in zip(lines, removed, strict=True)
        if is_removed
        for n in entry
    }
    kept = "".join(
        line for n, line in enumerate(text.splitlines(keepends=True)) if n not in gone
    )
    updated = (
        re.sub(r"^activities:", "activities: []", kept, count=1, flags=re.MULTILINE)
        if all(removed)
        else kept
    )
    left = [e for e, is_gone in zip(entries, removed, strict=True) if not is_gone]
    return check_curated_text(path, updated, {**before, "activities": left})


def remove_activities(album_dir: Path, types: Sequence[Activity]) -> None:
    """Remove the entries of *types* from the activities of *album_dir*."""
    updated = plan_activities_removal(album_dir, types)
    if updated is not None:
        write_curated_text(activities_path(album_dir), updated)


def plan_activity_rename(album_dir: Path, old: Activity, new: Activity) -> str | None:
    """
    Return the ``activities.yaml`` of *album_dir* once its activity *old* is *new*.

    What else the entry says stays as it is. An album that has *new* already only
    loses the entry of *old*; ``None`` when it has no *old*. Raises
    :class:`CuratedLayoutError` when the file has to be edited by hand.
    """
    path = activities_path(album_dir)
    before = load_yaml_mapping(path) or {}
    types = parse_activity_types(before)
    if old not in types:
        return None
    if new in types:
        return plan_activities_removal(album_dir, [old])
    text = path.read_text(encoding="utf-8")
    marks = [
        (value.start_mark.index, value.end_mark.index)
        for entry in _entry_nodes(text, "activities")
        if isinstance(entry, yaml.MappingNode)
        for name, value in entry.value
        if name.value == "type" and value.value == old
    ]
    updated = text
    # From the last, so that the positions of the others stay right.
    for start, end in reversed(marks):
        updated = f"{updated[:start]}{json.dumps(new)}{updated[end:]}"
    listed = before["activities"]
    renamed = [
        {**e, "type": new} if isinstance(e, dict) and e.get("type") == old else e
        for e in (listed if isinstance(listed, list) else [])
    ]
    return check_curated_text(path, updated, {**before, "activities": renamed})


def rename_activity(album_dir: Path, old: Activity, new: Activity) -> None:
    """Make the change :func:`plan_activity_rename` plans."""
    updated = plan_activity_rename(album_dir, old, new)
    if updated is not None:
        write_curated_text(activities_path(album_dir), updated)


def plan_album_kind(album_dir: Path, kind: AlbumKind) -> str | None:
    """
    Return the ``metadata.yaml`` of *album_dir* once it says *kind*.

    ``None`` when it does. Its other lines stay as they are, or
    :class:`CuratedLayoutError` is raised.
    """
    if load_curated_metadata(album_dir).kind is kind:
        return None
    path = curated_metadata_path(album_dir)
    before = load_yaml_mapping(path) or {}
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    line = f"kind: {kind}"
    updated, found = re.subn(
        r"^kind:[^#\n]*?(?=[ \t]*(#.*)?$)",
        line,
        text,
        count=1,
        flags=re.MULTILINE,
    )
    separator = "\n" if text and not text.endswith("\n") else ""
    return check_curated_text(
        path,
        updated if found else f"{text}{separator}{line}\n",
        {**before, "kind": str(kind)},
    )


def set_album_kind(album_dir: Path, kind: AlbumKind) -> None:
    """Write the *kind* of *album_dir* in its ``metadata.yaml``."""
    updated = plan_album_kind(album_dir, kind)
    if updated is not None:
        write_curated_text(curated_metadata_path(album_dir), updated)


def find_curated_files(album_dir: Path) -> list[Path]:
    """Return the curated files of *album_dir*, relative to it, sorted."""
    return sorted(
        path.relative_to(album_dir)
        for path in (album_dir / PHOTREE_DIR / CURATED_DIR).rglob("*")
        if path.is_file() and not is_system_file(path.name)
    )


def read_curated_files(album_dir: Path) -> dict[Path, bytes]:
    """Return the content of each curated file of *album_dir*, by relative path."""
    return {
        path: (album_dir / path).read_bytes() for path in find_curated_files(album_dir)
    }


def write_curated_files(album_dir: Path, files: Mapping[Path, bytes]) -> None:
    """
    Write *files*, as :func:`read_curated_files` returns them, into *album_dir*.

    For an album being built in a staging area: the writes are not logged.
    """
    for path, content in files.items():
        (album_dir / path).parent.mkdir(parents=True, exist_ok=True)
        (album_dir / path).write_bytes(content)
