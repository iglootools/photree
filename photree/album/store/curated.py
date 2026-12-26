"""
The files a person wrote about an album, in its ``.photree/curated/``.

Nothing can rebuild one, so a command that replaces or deletes an album's
``.photree/`` carries over every file of the directory, or refuses. It never
lists them by name: a new kind of curated file is kept with no change here.
photree reads two things in them: the activities of an album, for the themes, and
its links to GPS tracks. It writes one: the activities given to an import.
They are handled as bytes, since a rewrite would lose the comments of a file
edited by hand.
"""

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

import yaml

from photree.album.store.protocol import CURATED_DIR
from photree.common.filechanges import make_dirs, replacing
from photree.common.fs import is_system_file
from photree.common.replacement import replaced_file
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import load_yaml_mapping, read_or_none

ACTIVITIES_YAML = "activities.yaml"


def activities_path(album_dir: Path) -> Path:
    """Return where the activities of *album_dir* are written, if they are."""
    return album_dir / PHOTREE_DIR / CURATED_DIR / ACTIVITIES_YAML


def parse_activity_types(activities: dict[str, object]) -> frozenset[str]:
    """Return the ``type`` of each entry of the ``activities`` list."""
    entries = activities.get("activities")
    return (
        frozenset(
            str(entry["type"])
            for entry in entries
            if isinstance(entry, dict) and "type" in entry
        )
        if isinstance(entries, list)
        else frozenset()
    )


def load_activity_types(album_dir: Path) -> frozenset[str]:
    """
    Return the types of activity of *album_dir*, such as ``hiking``.

    A file that cannot be read has none: ``gallery check`` reports it.
    """
    raw = read_or_none(load_yaml_mapping, activities_path(album_dir))
    return parse_activity_types(raw or {})


class ActivitiesLayoutError(ValueError):
    """A curated file that activities cannot be added to without rewriting it."""

    def __init__(self, path: Path) -> None:
        """Build the error from the path of the file."""
        self.path = path
        super().__init__(f"activities cannot be added to {path}: add them by hand")


_ACTIVITIES_KEY = re.compile(r"^activities:[ \t]*(\[\])?[ \t]*(#.*)?$\n?", re.MULTILINE)


def _with_activities(text: str, types: Sequence[str]) -> str:
    """Return *text* with an entry for each of *types*, its other lines as they are."""
    key = _ACTIVITIES_KEY.search(text)
    rest = text[key.end() :] if key is not None else ""
    indent = rest[: len(rest) - len(rest.lstrip(" "))] if key is not None else ""
    entries = "".join(
        f"{indent if rest.lstrip().startswith('-') else ''}- type: {json.dumps(t)}\n"
        for t in types
    )
    before = text[: key.start()] if key is not None else text
    separator = "\n" if before and not before.endswith("\n") else ""
    line = (
        f"{key[0].rstrip()}\n"
        if key is not None and key[1] is None
        else "activities:\n"
    )
    return f"{before}{separator}{line}{entries}{rest}"


def add_activities(album_dir: Path, types: Sequence[str]) -> None:
    """
    Add an entry for each of *types* the activities of *album_dir* lack.

    Lines are added to the file and none is changed. Raises
    :class:`ActivitiesLayoutError` when it is laid out so that they cannot be.
    """
    path = activities_path(album_dir)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    before = (load_yaml_mapping(path) if text else None) or {}
    known = parse_activity_types(before)
    missing = [t for t in dict.fromkeys(types) if t not in known]
    if not missing:
        return
    updated = _with_activities(text, missing)
    try:
        after = yaml.safe_load(updated)
    except yaml.YAMLError as exc:
        raise ActivitiesLayoutError(path) from exc
    listed = before.get("activities") or []
    expected = [
        *({"type": t} for t in missing),
        *(listed if isinstance(listed, list) else []),
    ]
    if after != {**before, "activities": expected}:
        raise ActivitiesLayoutError(path)
    make_dirs(path.parent)
    with replacing(path), replaced_file(path) as f:
        f.write(updated.encode())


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
