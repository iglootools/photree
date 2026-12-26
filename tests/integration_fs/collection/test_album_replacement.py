from pathlib import Path

from photree.collection.album_replacement import (
    carry_out_album_replacement,
    plan_album_replacement,
)
from photree.collection.store.metadata import load_collection_metadata
from photree.foundation.layout import COLLECTIONS_DIR, THEMES_DIR
from tests.testkit import make_collection, make_event, make_gallery


def _albums(collection_dir: Path) -> list[str]:
    metadata = load_collection_metadata(collection_dir)
    assert metadata is not None
    return metadata.albums


def test_merged_album_stays_in_one_event_and_in_every_theme(tmp_path: Path) -> None:
    gallery = make_gallery(tmp_path)
    themes = gallery / COLLECTIONS_DIR / THEMES_DIR
    collections = [
        make_event(gallery, "2024-07-14 - A", albums=["one"])[0],
        make_event(gallery, "2024-07-15 - B", albums=["two"])[0],
        make_collection(themes, "C", albums=["one"])[0],
        make_collection(themes, "D", albums=["two", "other"])[0],
    ]

    carry_out_album_replacement(
        plan_album_replacement(gallery, {"one": ("new",), "two": ("new",)}),
    )

    assert [_albums(c) for c in collections] == [["new"], [], ["new"], ["new", "other"]]
