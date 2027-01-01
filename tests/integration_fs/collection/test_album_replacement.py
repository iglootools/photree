from pathlib import Path

from photree.collection.album_replacement import (
    carry_out_album_replacement,
    plan_album_replacement,
)
from photree.collection.store.metadata import load_collection_metadata
from photree.foundation.ids import AlbumId
from tests.testkit import make_event, make_gallery, make_selection

_ONE = AlbumId("one")
_TWO = AlbumId("two")
_NEW = AlbumId("new")
_OTHER = AlbumId("other")


def _albums(collection_dir: Path) -> list[AlbumId]:
    metadata = load_collection_metadata(collection_dir)
    assert metadata is not None
    return metadata.albums


def test_merged_album_stays_in_one_event_and_in_every_selection(tmp_path: Path) -> None:
    gallery = make_gallery(tmp_path)
    collections = [
        make_event(gallery, "2024-07-14 - A", albums=[_ONE])[0],
        make_event(gallery, "2024-07-15 - B", albums=[_TWO])[0],
        make_selection(gallery, "C", albums=[_ONE])[0],
        make_selection(gallery, "D", albums=[_TWO, _OTHER])[0],
    ]

    carry_out_album_replacement(
        plan_album_replacement(gallery, {_ONE: (_NEW,), _TWO: (_NEW,)}),
    )

    assert [_albums(c) for c in collections] == [[_NEW], [], [_NEW], [_NEW, _OTHER]]
