"""
The files a person wrote about an album, in its ``.photree/curated/``.

Nothing can rebuild one, so a command that replaces or deletes an album's
``.photree/`` carries over every file of the directory, or refuses. It never
lists them by name: a new kind of curated file is kept with no change here.
photree reads two things in them: the activities of an album, for the themes, and
its links to GPS tracks. It adds the activities given to an import.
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
from photree.foundation.activity import Activity
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import load_yaml_mapping

ACTIVITIES_YAML = "activities.yaml"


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
    """A curated file that entries cannot be added to without rewriting it."""

    def __init__(self, path: Path) -> None:
        """Build the error from the path of the file."""
        self.path = path
        super().__init__(f"nothing can be added to {path}: edit it by hand")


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
    try:
        after = yaml.safe_load(updated)
    except yaml.YAMLError as exc:
        raise CuratedLayoutError(path) from exc
    if after != {**before, key: [*({field: v} for v in missing), *listed]}:
        raise CuratedLayoutError(path)
    return updated


def add_entries(album_dir: Path, key: str, field: str, values: Sequence[str]) -> None:
    """Add to ``activities.yaml`` what :func:`plan_entries` says it lacks."""
    updated = plan_entries(album_dir, key, field, values)
    if updated is None:
        return
    path = activities_path(album_dir)
    make_dirs(path.parent)
    with replacing(path), replaced_file(path) as f:
        f.write(updated.encode())


def add_activities(album_dir: Path, types: Sequence[Activity]) -> None:
    """Add an entry for each of *types* the activities of *album_dir* lack."""
    add_entries(album_dir, "activities", "type", types)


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
