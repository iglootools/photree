"""The events ``gallery refresh`` keeps for the albums that are in no other."""

from pathlib import Path

import pytest

from photree.album.store.curated import (
    AlbumKind,
    curated_metadata_path,
    set_album_kind,
)
from photree.collection.refresh import (
    CollectionRefreshPlan,
    plan_collection_refresh,
    planned_refresh_result,
    refresh_collections,
)
from photree.collection.refresh.result import (
    CollectionRefreshErrorKind,
    CollectionRefreshResult,
)
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import CollectionMetadata, SelectionSubject
from photree.foundation.layout import COLLECTIONS_DIR, EVENTS_DIR
from tests.fakes import invoke_cli
from tests.testkit import (
    make_event,
    make_gallery,
    make_gallery_album,
    make_selection,
    tree_snapshot,
    write_file,
)

_LAKE = "2024-07-14 - Lake"


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path, faces_enabled=False)


def _events(gallery: Path) -> dict[str, CollectionMetadata]:
    root = gallery / COLLECTIONS_DIR / EVENTS_DIR
    return {
        d.name: metadata
        for d in discover_collections(root)
        if (metadata := load_collection_metadata(d)) is not None
    }


def _event_dir(gallery: Path, name: str) -> Path:
    return gallery / COLLECTIONS_DIR / EVENTS_DIR / name[:4] / name


def _refresh(gallery: Path) -> CollectionRefreshResult:
    """Refresh twice: the second finds nothing left to do."""
    result = refresh_collections(gallery)
    assert result.success, result.errors
    assert refresh_collections(gallery) == CollectionRefreshResult()
    return result


def _update(event_dir: Path, **fields: object) -> None:
    metadata = load_collection_metadata(event_dir)
    assert metadata is not None
    save_collection_metadata(event_dir, metadata.model_copy(update=fields))


class TestCreate:
    @pytest.mark.parametrize(
        ("albums", "event"),
        [
            (["2024-07-14 - Lake @ Sintra"], "2024-07-14 - Lake @ Sintra"),
            (["2024-07-14 - Lake [private]"], "2024-07-14 - Lake [private]"),
            (["2024-07-14 - Lake", "2024-07-14 - Lake [private]"], _LAKE),
            (["2024-07-14 - 01 - Lake", "2024-07-14 - 02 - Lake"], _LAKE),
        ],
        ids=["location", "private", "public-and-private", "parts"],
    )
    def test_event_has_the_name_of_its_album(
        self,
        gallery: Path,
        albums: list[str],
        event: str,
    ) -> None:
        ids = {make_gallery_album(gallery, name)[1] for name in albums}

        assert _refresh(gallery).created_events == (event,)

        [(name, metadata)] = _events(gallery).items()
        assert name == event
        assert set(metadata.albums) == ids
        assert metadata.follows_its_album

    def test_a_series_goes_in_the_title(self, gallery: Path) -> None:
        make_gallery_album(gallery, "2024-07-14 - Trip - Lake")
        make_gallery_album(gallery, "2024-07-15 - Trip - Hills")

        _refresh(gallery)

        assert set(_events(gallery)) == {
            "2024-07-14 - Trip, Lake",
            "2024-07-15 - Trip, Hills",
        }

    def test_none_for_what_is_no_event_or_is_in_one(self, gallery: Path) -> None:
        _, held = make_gallery_album(gallery, "2024-07-14 - 02 - Lake")
        make_gallery_album(gallery, "2024-08 - Bits", kind=AlbumKind.MISCELLANEOUS)
        # Not in the event of its name: two of one name would not fit.
        make_gallery_album(gallery, "2024-07-14 - 01 - Walk")
        make_event(gallery, "2024 - walk", albums=[held])

        assert _refresh(gallery).created_events == ()

        assert set(_events(gallery)) == {"2024-07-14 - walk"}

    def test_a_dry_run_says_so_and_writes_nothing(self, gallery: Path) -> None:
        make_gallery_album(gallery, _LAKE)
        before = tree_snapshot(gallery)

        plan = plan_collection_refresh(gallery)

        assert isinstance(plan, CollectionRefreshPlan)
        assert planned_refresh_result(plan).created_events == (_LAKE,)
        assert tree_snapshot(gallery) == before

    def test_a_directory_in_the_way_stops_the_refresh(self, gallery: Path) -> None:
        make_gallery_album(gallery, _LAKE)
        write_file(_event_dir(gallery, _LAKE) / "note.txt", "mine")

        [error] = refresh_collections(gallery).errors

        assert error.kind is CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS
        assert (error.path, error.target) == (None, _event_dir(gallery, _LAKE))

    def test_a_kind_it_cannot_read_stops_the_refresh(self, gallery: Path) -> None:
        album, _ = make_gallery_album(gallery, _LAKE)
        write_file(curated_metadata_path(album), "kind: random\n")

        [error] = refresh_collections(gallery).errors

        assert error.kind is CollectionRefreshErrorKind.ALBUM_UNREADABLE_CURATED
        assert _events(gallery) == {}


class TestFollow:
    @pytest.fixture
    def album(self, gallery: Path) -> Path:
        album, _ = make_gallery_album(gallery, _LAKE)
        _refresh(gallery)
        return album

    def test_event_follows_the_name_of_its_album(
        self,
        gallery: Path,
        album: Path,
    ) -> None:
        before = _events(gallery)[_LAKE]
        album.rename(album.with_name("2024-07-15 - Pond @ Sintra"))

        result = _refresh(gallery)

        assert result.renamed == ((_LAKE, "2024-07-15 - Pond @ Sintra"),)
        assert _events(gallery) == {"2024-07-15 - Pond @ Sintra": before}

    def test_two_albums_can_exchange_their_names(
        self,
        gallery: Path,
        album: Path,
    ) -> None:
        other, _ = make_gallery_album(gallery, "2024-07-15 - Pond")
        _refresh(gallery)
        before = _events(gallery)
        other.rename(other.with_name("moving"))
        album.rename(other)
        other.with_name("moving").rename(album)

        _refresh(gallery)

        assert _events(gallery) == {
            "2024-07-15 - Pond": before[_LAKE],
            _LAKE: before["2024-07-15 - Pond"],
        }

    def test_it_goes_when_the_album_is_miscellaneous(
        self,
        gallery: Path,
        album: Path,
    ) -> None:
        set_album_kind(album, AlbumKind.MISCELLANEOUS)

        assert _refresh(gallery).removed_events == (_LAKE,)
        assert not _event_dir(gallery, _LAKE).exists()

    def test_it_goes_when_the_album_joins_another_event(
        self,
        gallery: Path,
        album: Path,
    ) -> None:
        listed = _events(gallery)[_LAKE].albums
        # The event that takes the album takes its name too.
        make_event(gallery, "Lake", albums=listed)

        result = _refresh(gallery)

        assert album.is_dir()
        assert result.removed_events == (_LAKE,)
        assert not _events(gallery)[_LAKE].follows_its_album

    @pytest.mark.parametrize(
        "fields",
        [{"activities": ["trip"]}, {"collections": ["other"]}],
        ids=["activities", "nested-event"],
    )
    def test_it_is_the_users_once_they_change_it(
        self,
        gallery: Path,
        album: Path,
        fields: dict[str, object],
    ) -> None:
        _update(_event_dir(gallery, _LAKE), **fields)
        album.rename(album.with_name("2024-07-15 - Pond"))

        _refresh(gallery)

        # Only its date follows.
        assert list(_events(gallery)) == ["2024-07-15 - Lake"]
        assert not _events(gallery)["2024-07-15 - Lake"].follows_its_album

    def test_it_is_the_users_once_another_album_joins_it(
        self,
        gallery: Path,
        album: Path,
    ) -> None:
        _, hills = make_gallery_album(gallery, "2024-07-15 - Hills")
        _update(
            _event_dir(gallery, _LAKE),
            albums=[*_events(gallery)[_LAKE].albums, hills],
        )

        _refresh(gallery)

        assert album.is_dir()
        assert list(_events(gallery)) == ["2024-07-14--2024-07-15 - Lake"]

    @pytest.mark.parametrize("use", ["event", "selection-of", "selection", "file"])
    def test_one_the_user_made_use_of_is_not_removed(
        self,
        gallery: Path,
        album: Path,
        use: str,
    ) -> None:
        event_id = _events(gallery)[_LAKE].id
        match use:
            case "event":
                make_event(gallery, "2024-07-14 - Trip", collections=[event_id])
            case "selection":
                make_selection(gallery, "Best", collections=[event_id])
            case "selection-of":
                selection, _ = make_selection(gallery, "Best")
                _update(selection, of=SelectionSubject(collection=event_id))
            case _:
                write_file(_event_dir(gallery, _LAKE) / "note.txt", "mine")
        set_album_kind(album, AlbumKind.MISCELLANEOUS)

        assert _refresh(gallery).removed_events == ()
        assert not _events(gallery)[_LAKE].follows_its_album


class TestImport:
    """An event of its own does not keep an album from joining another."""

    @pytest.fixture
    def album(self, gallery: Path) -> Path:
        album, _ = make_gallery_album(gallery, _LAKE)
        _refresh(gallery)
        return album

    def test_album_is_imported_by_the_name_it_shares_with_its_event(
        self,
        gallery: Path,
        album: Path,
    ) -> None:
        trip, _ = make_event(gallery, "Trip")
        write_file(trip / "to-import.csv", f"entry,date\n{album.name},\n")

        result = invoke_cli(
            ["collection", "import", "-c", str(trip), "-g", str(gallery)],
        )

        assert result.exit_code == 0, result.output
        assert f"removed event: {_LAKE}" in result.output
        assert list(_events(gallery)) == ["2024-07-14 - Trip"]


def test_first_refresh_counts_the_events_it_makes(gallery: Path) -> None:
    for day in range(1, 8):
        make_gallery_album(gallery, f"2024-07-0{day} - Walk")

    result = invoke_cli(["gallery", "refresh", "-g", str(gallery), "--dry-run"])

    assert "new events of one album: 7" in result.output
