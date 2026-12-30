"""The ``albums merge`` command, end to end."""

from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import Result

from photree.album.store.media_metadata import load_media_metadata
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE
from photree.album.store.metadata import load_album_metadata
from photree.album.store.needs_rebuild import mark_for_rebuild, needs_rebuild
from photree.album.store.protocol import CURATED_DIR
from photree.collection.store.metadata import load_collection_metadata
from photree.foundation.layout import PHOTREE_DIR
from tests.fakes import (
    ALL_DEPS_RUNTIME,
    WRITTEN_TIMESTAMPS_RUNTIME,
    RecordingAlbumsRefresh,
    invoke_cli,
)
from tests.testkit import (
    file_names,
    make_era,
    make_event,
    make_gallery,
    make_timed_album,
    tree_snapshot,
    write_file,
)


def _invoke(
    *albums: Path,
    flags: tuple[str, ...] = (),
    refresh: RecordingAlbumsRefresh | None = None,
) -> Result:
    dirs = [arg for album in albums for arg in ("-a", str(album))]
    return invoke_cli(
        ["albums", "merge", *dirs, *flags],
        runtime=replace(
            ALL_DEPS_RUNTIME,
            refresh_albums=refresh or RecordingAlbumsRefresh(),
        ),
    )


def _merge(*albums: Path, flags: tuple[str, ...] = ()) -> str:
    result = _invoke(*albums, flags=flags)
    assert result.exit_code == 0, result.output
    return " ".join(result.output.split())


def _refused(root: Path, *albums: Path) -> str:
    """Check that the merge is refused, changing nothing; return the reason."""
    before = tree_snapshot(root)

    result = _invoke(*albums)

    assert result.exit_code == 1, result.output
    assert tree_snapshot(root) == before
    return " ".join(result.output.split())


def _album(parent: Path, name: str, *stems: str, archive: str = "std-main") -> Path:
    photos = dict.fromkeys(stems, f"{name[:10]}T10:00:00")
    return make_timed_album(parent / name, {archive: photos})


def _refresh(album: Path) -> None:
    result = invoke_cli(["album", "refresh", "-a", str(album)])
    assert result.exit_code == 0, result.output


def _id(album: Path) -> str:
    metadata = load_album_metadata(album)
    assert metadata is not None
    return metadata.id


def _photos(album: Path, archive: str = "std-main") -> set[str]:
    return {Path(n).stem for n in file_names(album / archive / "orig-img")}


class TestMerge:
    def test_first_album_takes_the_others_and_their_dates(self, tmp_path: Path) -> None:
        peak = _album(tmp_path, "2024-07-16 - Trip - Peak", "a")
        lake = _album(tmp_path, "2024-07-14 - Lake", "b")
        town = _album(tmp_path, "2024-07-15 - Town", "c", archive="std-nelu")
        kept = _id(peak)

        _merge(peak, lake, town)

        merged = tmp_path / "2024-07-14--2024-07-16 - Trip - Peak"
        assert [p.name for p in tmp_path.iterdir()] == [merged.name]
        assert _id(merged) == kept
        assert _photos(merged) == {"a", "b"}
        assert _photos(merged, "std-nelu") == {"c"}

    @pytest.mark.parametrize("name", ["location.yaml", "later/notes.txt"])
    def test_first_album_keeps_its_curated_file(
        self,
        tmp_path: Path,
        name: str,
    ) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")
        write_file(first / PHOTREE_DIR / CURATED_DIR / name, "areas: []\n")

        _merge(first, second)

        merged = tmp_path / "2024-07-14--2024-07-15 - A"
        kept = merged / PHOTREE_DIR / CURATED_DIR / name
        assert kept.read_text(encoding="utf-8") == "areas: []\n"

    def test_all_parts_of_a_day_lose_their_number(self, tmp_path: Path) -> None:
        parts = [_album(tmp_path, f"2024-07-14 - 0{n} - A", f"p{n}") for n in (1, 2)]

        _merge(*parts)

        assert [p.name for p in tmp_path.iterdir()] == ["2024-07-14 - A"]

    def test_target_may_be_the_name_of_a_merged_album(self, tmp_path: Path) -> None:
        second = _album(tmp_path, "2024-07-14 - 02 - A", "b")
        first = _album(tmp_path, "2024-07-14 - 01 - A", "a")
        _album(tmp_path, "2024-07-14 - 03 - A", "c")
        kept = _id(second)

        _merge(second, first)

        assert _id(first) == kept
        assert _photos(first) == {"a", "b"}
        assert not second.exists()

    def test_other_albums_of_the_directory_are_left_alone(self, tmp_path: Path) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")
        other = _album(tmp_path, "2024-07-16 - C", "c")
        before = tree_snapshot(other)

        _merge(first, second)

        assert tree_snapshot(other) == before

    def test_dry_run_changes_nothing(self, tmp_path: Path) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")
        before = tree_snapshot(tmp_path)

        output = _merge(first, second, flags=("-n",))

        assert "[dry-run] Would merge 2 albums into" in output
        assert tree_snapshot(tmp_path) == before

    def test_outside_a_gallery_the_merged_album_is_refreshed(
        self,
        tmp_path: Path,
    ) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")

        refresh = RecordingAlbumsRefresh()

        result = _invoke(first, second, refresh=refresh)

        assert result.exit_code == 0, result.output
        merged = tmp_path / "2024-07-14--2024-07-15 - A"
        assert refresh.refreshed == [(merged.resolve(),)]

    def test_media_keep_their_ids(self, tmp_path: Path) -> None:
        parent = make_gallery(tmp_path, faces_enabled=False) / "albums/2024"
        albums = [
            _album(parent, "2024-07-14 - A", "a"),
            _album(parent, "2024-07-15 - B", "b"),
        ]
        for album in albums:
            _refresh(album)
        ids = [m for a in albums if (m := load_media_metadata(a)) is not None]

        _merge(*albums)

        merged = load_media_metadata(parent / "2024-07-14--2024-07-15 - A")
        assert merged is not None
        assert merged.media_sources[DEFAULT_MEDIA_SOURCE].images == {
            key: value
            for m in ids
            for key, value in m.media_sources[DEFAULT_MEDIA_SOURCE].images.items()
        }

    def test_undoes_a_split(self, tmp_path: Path) -> None:
        parent = make_gallery(tmp_path, faces_enabled=False) / "albums/2024"
        times = {k: f"2024-07-14T1{n}:00:00" for n, k in enumerate("abcd")}
        album = make_timed_album(parent / "2024-07-14 - Lake", {"std-main": times})
        _refresh(album)
        kept, media = _id(album), load_media_metadata(album)
        split = invoke_cli(
            ["album", "split", "-a", str(album), "--max-media", "2"],
            runtime=WRITTEN_TIMESTAMPS_RUNTIME,
        )
        assert split.exit_code == 0, split.output

        _merge(*sorted(parent.iterdir()))

        assert [p.name for p in parent.iterdir()] == [album.name]
        assert _id(album) == kept
        assert load_media_metadata(album) == media
        assert _photos(album) == set("abcd")
        assert len(file_names(album / "main-jpg")) == 4

    def test_browsable_dirs_one_album_lacks_are_marked_for_rebuild(
        self,
        tmp_path: Path,
    ) -> None:
        """Else ``fix --rm-upstream`` would take the photos for deleted ones."""
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")
        write_file(first / "main-img/a.jpg")
        write_file(first / "main-jpg/a.jpg")
        write_file(second / "main-img/b.jpg")
        write_file(second / "main-jpg/b.jpg")
        mark_for_rebuild(second, "main-jpg")
        (second / "main-img/b.jpg").unlink()

        _merge(first, second)

        merged = tmp_path / "2024-07-14--2024-07-15 - A"
        assert needs_rebuild(merged, "main-img")
        assert needs_rebuild(merged, "main-jpg")

    def test_gallery_follows(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        first = _album(gallery / "albums/2025", "2025-01-01 - Eve", "b")
        second = _album(gallery / "albums/2024", "2024-12-31 - Dusk", "a")
        kept, gone = _id(first), _id(second)
        eras = [make_era(gallery, name, periods=["2024"]) for name in ("A", "B")]
        event, _ = make_event(gallery, "2024-12-31 - Trip", albums=[gone])
        make_event(gallery, "2025-01-01 - Year", albums=[kept])

        output = _merge(first, second)

        merged = gallery / "albums/2024/2024-12-31--2025-01-01 - Eve"
        assert _photos(merged) == {"a", "b"}
        assert not first.exists()
        # An album is in one event at most: the first keeps the merged one.
        lists = {
            event.name: metadata.albums
            for event in gallery.glob("collections/events/*/*")
            if (metadata := load_collection_metadata(event)) is not None
        }
        assert lists == {
            "2024-12-31--2025-01-01 - Trip": [kept],
            "2025-01-01 - Year": [],
        }
        assert event.name in output
        for era in eras:
            in_era = load_collection_metadata(era)
            assert in_era is not None
            assert len(in_era.collections) == 1
        shown = gallery.glob("browsable/public/albums/by-year/*/*")
        assert [p.name for p in shown] == [merged.name]


class TestRefusals:
    @pytest.mark.parametrize("count", [0, 1])
    def test_fewer_than_two_albums(self, tmp_path: Path, count: int) -> None:
        albums = [_album(tmp_path, "2024-07-14 - A", "a")][:count]

        result = _invoke(*albums)

        assert result.exit_code == 2
        assert "at least two albums" in result.output

    def test_scanning_a_directory_is_not_offered(self, tmp_path: Path) -> None:
        result = invoke_cli(["albums", "merge", "-d", str(tmp_path)])

        assert result.exit_code == 2

    def test_same_album_twice(self, tmp_path: Path) -> None:
        album = _album(tmp_path, "2024-07-14 - A", "a")

        assert "more than once" in _refused(tmp_path, album, album / ".." / album.name)

    def test_same_photo_in_both(self, tmp_path: Path) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "A")

        reason = _refused(tmp_path, first, second)

        assert "2024-07-15 - B/std-main/orig-img/A.jpg" in reason

    def test_private_with_public(self, tmp_path: Path) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-14 - B [private]", "b")

        assert "[private]" in _refused(tmp_path, first, second)

    def test_media_source_of_two_types(self, tmp_path: Path) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "IMG_0001", archive="ios-main")

        assert "iOS in one album and std" in _refused(tmp_path, first, second)

    def test_file_the_merge_would_delete(self, tmp_path: Path) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")
        write_file(second / "notes.txt")
        write_file(second / ".DS_Store")

        reason = _refused(tmp_path, first, second)

        assert "2024-07-15 - B/notes.txt" in reason
        assert ".DS_Store" not in reason

    @pytest.mark.parametrize("name", ["location.yaml", "later/notes.txt"])
    def test_curated_file_the_merge_would_delete(
        self,
        tmp_path: Path,
        name: str,
    ) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")
        write_file(second / PHOTREE_DIR / CURATED_DIR / name, "areas: []\n")

        assert name in _refused(tmp_path, first, second)

    def test_curated_file_the_first_album_holds_too_is_no_reason(
        self,
        tmp_path: Path,
    ) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")
        for album in (first, second):
            write_file(album / PHOTREE_DIR / CURATED_DIR / "location.yaml", "same")

        _merge(first, second)

    def test_curated_file_with_another_content_is_a_reason(
        self,
        tmp_path: Path,
    ) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")
        for album in (first, second):
            write_file(
                album / PHOTREE_DIR / CURATED_DIR / "location.yaml",
                album.name,
            )

        assert "location.yaml" in _refused(tmp_path, first, second)

    def test_what_finder_leaves_in_the_curated_directory_is_no_reason(
        self,
        tmp_path: Path,
    ) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")
        write_file(second / PHOTREE_DIR / CURATED_DIR / ".DS_Store")

        _merge(first, second)

    def test_other_gallery(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        first = _album(gallery / "albums/2024", "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")

        assert "not in the same gallery" in _refused(tmp_path, first, second)

    def test_target_taken(self, tmp_path: Path) -> None:
        first = _album(tmp_path, "2024-07-14 - A", "a")
        second = _album(tmp_path, "2024-07-15 - B", "b")
        (tmp_path / "2024-07-14--2024-07-15 - A").mkdir()

        assert "already exists" in _refused(tmp_path, first, second)
