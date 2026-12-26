from pathlib import Path

import pytest

from photree.collection.store.kind import find_collection_kind
from photree.collection.store.protocol import CollectionKind


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("/g/collections/events/2024/2024-07 - Iceland", CollectionKind.EVENT),
        ("/g/collections/events/Someday", CollectionKind.EVENT),
        ("/g/collections/themes/Hiking", CollectionKind.THEME),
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
