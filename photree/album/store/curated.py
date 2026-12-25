"""
The files a person wrote about an album, in its ``.photree/curated/``.

Nothing can rebuild one, so a command that replaces or deletes an album's
``.photree/`` carries over every file of the directory, or refuses. It never
lists them by name: a new kind of curated file is kept with no change here.
They are handled as bytes, since a rewrite would lose the comments of a file
edited by hand.
"""

from collections.abc import Mapping
from pathlib import Path

from photree.album.store.protocol import CURATED_DIR
from photree.common.fs import is_system_file
from photree.foundation.layout import PHOTREE_DIR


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
