"""
The images of an album that no image engine it was refreshed with could read.

A refresh records them where it notices them: in the mark of the JPEG directory
(:mod:`photree.album.store.needs_rebuild`) and beside the face state
(:mod:`photree.album.derived.faces.store`). Read from there rather than carried in the
result of each command, they are also there for a check, and on another machine.
"""

from dataclasses import dataclass
from pathlib import Path

from photree.album.derived.faces.protocol import FACES_UNSUPPORTED_SUFFIX
from photree.album.derived.faces.store import faces_dir, load_unsupported_images
from photree.album.store.media_source import MediaSourceName
from photree.album.store.needs_rebuild import find_unsupported


@dataclass(frozen=True)
class UnsupportedImage:
    """An image an image engine could not read, and what the album lacks for it."""

    file_name: str
    directory: str
    """The JPEG directory it was to be converted to, or its media source's name."""
    engine: str
    """The identity of the engine that tried."""


def find_unsupported_images(album_dir: Path) -> tuple[UnsupportedImage, ...]:
    """
    Return the images the last refresh of *album_dir* could not read.

    One both unconverted and without faces is returned once, for its JPEG.
    """
    converted = tuple(
        UnsupportedImage(file_name, subdir, images.engine)
        for subdir, images in find_unsupported(album_dir)
        for file_name in images.files
    )
    names = frozenset(image.file_name for image in converted)
    return (
        *converted,
        *(image for image in _without_faces(album_dir) if image.file_name not in names),
    )


def _without_faces(album_dir: Path) -> tuple[UnsupportedImage, ...]:
    sources = [
        MediaSourceName(path.name.removesuffix(FACES_UNSUPPORTED_SUFFIX))
        for path in sorted(faces_dir(album_dir).glob(f"*{FACES_UNSUPPORTED_SUFFIX}"))
    ]
    return tuple(
        UnsupportedImage(image.file_name, source, recorded.engine)
        for source in sources
        if (recorded := load_unsupported_images(album_dir, source)) is not None
        for image in recorded.images.values()
    )
