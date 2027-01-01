"""How many people were in an album, as far as it tells."""

from pathlib import Path

from photree.album.derived.faces.protocol import FACES_DATA_SUFFIX
from photree.album.derived.faces.store import faces_dir, read_most_faces
from photree.foundation.metadata_io import read_or_none
from photree.people.register import load_album_people


def count_people_seen(album_dir: Path) -> int:
    """
    Return how many people were in *album_dir* at least.

    That is the people it names, or the clear faces of the photo that has the
    most, whichever is more: a photo tells of those nobody named, and a name of
    those no group photo has. The faces of all its photos are not added up, since
    the same people are in many. A file that cannot be read tells of nobody:
    ``gallery check`` reports it.
    """
    directory = faces_dir(album_dir)
    return max(
        len(read_or_none(load_album_people, album_dir) or ()),
        *(
            read_or_none(read_most_faces, path) or 0
            for path in (
                sorted(directory.glob(f"*{FACES_DATA_SUFFIX}"))
                if directory.is_dir()
                else ()
            )
        ),
        0,
    )
