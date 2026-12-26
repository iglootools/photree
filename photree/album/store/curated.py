"""
The files a person wrote about an album, in its ``.photree/curated/``.

Nothing can rebuild one, so a command that replaces or deletes an album's
``.photree/`` carries over every file of the directory, or refuses. It never
lists them by name: a new kind of curated file is kept with no change here.
photree reads two things in them: the activities of an album, for the themes, and
its links to GPS tracks.
They are handled as bytes, since a rewrite would lose the comments of a file
edited by hand.
"""

from collections.abc import Mapping
from pathlib import Path

from photree.album.store.protocol import CURATED_DIR
from photree.common.fs import is_system_file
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
