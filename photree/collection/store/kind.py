"""
Tell what a collection is from where it is.

``collections/<kind>/…`` gives the kind, and
``collections/themes/<category>/…/<theme>`` the category of a theme, and the folders
the user groups themes in.
"""

from pathlib import Path

from photree.collection.store.protocol import (
    CATEGORY_DIRS,
    KIND_DIRS,
    CollectionKind,
    ThemeCategory,
)
from photree.foundation.layout import COLLECTIONS_DIR, THEMES_DIR

_KINDS_BY_DIR = {name: kind for kind, name in KIND_DIRS.items()}
_CATEGORIES_BY_DIR = {name: category for category, name in CATEGORY_DIRS.items()}


def _dirs_above(collection_dir: Path) -> tuple[str, ...]:
    """
    Return the directories between ``collections/`` and *collection_dir*.

    The innermost ``collections`` directory decides, so a gallery kept inside
    another ``collections`` reads the same.
    """
    parents = collection_dir.parts[:-1]
    return (
        parents[len(parents) - parents[::-1].index(COLLECTIONS_DIR) :]
        if COLLECTIONS_DIR in parents
        else ()
    )


def find_collection_kind(collection_dir: Path) -> CollectionKind | None:
    """
    Return the kind of the collection at *collection_dir*, an absolute path.

    ``None`` when it is not inside one of the kinds' directories, such as
    directly under ``collections/``.
    """
    match _dirs_above(collection_dir):
        case (kind_dir, *_):
            return _KINDS_BY_DIR.get(kind_dir)
        case _:
            return None


def find_theme_category(theme_dir: Path) -> ThemeCategory | None:
    """
    Return the category of the theme at *theme_dir*, an absolute path.

    ``None`` when it is not inside the directory of a category.
    """
    match _dirs_above(theme_dir):
        case (kind_dir, category_dir, *_) if kind_dir == THEMES_DIR:
            return _CATEGORIES_BY_DIR.get(category_dir)
        case _:
            return None


def find_theme_dirs(theme_dir: Path) -> tuple[str, ...]:
    """
    Return the category and the folders the theme at *theme_dir* is in, outermost first.

    Empty for a collection of another kind.
    """
    match _dirs_above(theme_dir):
        case (kind_dir, *dirs) if kind_dir == THEMES_DIR:
            return tuple(dirs)
        case _:
            return ()
