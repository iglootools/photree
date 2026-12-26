"""Tell a collection's kind from where it is: ``collections/<kind>/…``."""

from pathlib import Path

from photree.collection.store.protocol import KIND_DIRS, CollectionKind
from photree.foundation.layout import COLLECTIONS_DIR

_KINDS_BY_DIR = {name: kind for kind, name in KIND_DIRS.items()}


def find_collection_kind(collection_dir: Path) -> CollectionKind | None:
    """
    Return the kind of the collection at *collection_dir*, an absolute path.

    ``None`` when it is not inside one of the kinds' directories, such as
    directly under ``collections/``. The innermost ``collections`` directory
    decides, so a gallery kept inside another ``collections`` reads the same.
    """
    parents = collection_dir.parts[:-1]
    if COLLECTIONS_DIR not in parents:
        return None
    below = parents[len(parents) - parents[::-1].index(COLLECTIONS_DIR) :]
    return _KINDS_BY_DIR.get(below[0]) if below else None
