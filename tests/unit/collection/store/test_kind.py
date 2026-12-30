from pathlib import Path

import pytest

from photree.collection.store.kind import (
    find_collection_kind,
    find_theme_category,
    find_theme_dirs,
)
from photree.collection.store.protocol import CollectionKind, ThemeCategory


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("/g/collections/events/2024/2024-07 - Iceland", CollectionKind.EVENT),
        ("/g/collections/events/Someday", CollectionKind.EVENT),
        ("/g/collections/themes/People/Family", CollectionKind.THEME),
        ("/g/collections/selections/Best", CollectionKind.SELECTION),
        ("/collections/g/collections/selections/Best", CollectionKind.SELECTION),
        ("/g/collections/2024/2024-07 - Iceland", None),
        ("/g/collections/Best", None),
        ("/g/events/Best", None),
        ("/collections", None),
    ],
)
def test_the_directory_sets_the_kind(path: str, kind: CollectionKind | None) -> None:
    assert find_collection_kind(Path(path)) is kind


@pytest.mark.parametrize(
    ("path", "category"),
    [
        ("/g/collections/themes/People/Family", ThemeCategory.PEOPLE),
        (
            "/g/collections/themes/Outdoors and sports/Hiking",
            ThemeCategory.OUTDOORS_AND_SPORTS,
        ),
        ("/g/collections/themes/Hiking", None),
        ("/g/collections/themes/Sports/Hiking", None),
        ("/g/collections/themes/People/Work/Colleagues", ThemeCategory.PEOPLE),
        ("/g/collections/events/People/Family", None),
    ],
)
def test_the_directory_sets_the_category(
    path: str,
    category: ThemeCategory | None,
) -> None:
    assert find_theme_category(Path(path)) is category


@pytest.mark.parametrize(
    ("path", "dirs"),
    [
        ("/g/collections/themes/People/Family", ("People",)),
        ("/g/collections/themes/People/Work/Oslo/Team", ("People", "Work", "Oslo")),
        ("/g/collections/themes/Family", ()),
        ("/g/collections/events/2024/2024-07 - Iceland", ()),
    ],
)
def test_the_directories_above_a_theme(path: str, dirs: tuple[str, ...]) -> None:
    assert find_theme_dirs(Path(path)) == dirs
