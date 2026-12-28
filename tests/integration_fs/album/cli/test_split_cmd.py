"""The ``album split`` command, end to end, with capture times read from a fake."""

import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from typer.testing import Result

from photree.album.exif_cache.protocol import EXIF_CACHE_VERSION, ExifCache
from photree.album.exif_cache.store import exif_cache_dir, save_exif_cache
from photree.album.faces.store import FaceData, faces_dir, save_face_data
from photree.album.store.media_metadata import load_media_metadata
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE, MediaSourceName
from photree.album.store.metadata import load_album_metadata
from photree.album.store.needs_rebuild import mark_for_rebuild, needs_rebuild
from photree.album.store.protocol import CURATED_DIR
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import CollectionMembers
from photree.common.exif import set_exif_date_time
from photree.foundation.layout import PHOTREE_DIR
from tests.fakes import (
    WRITTEN_TIMESTAMPS_RUNTIME,
    RecordingAlbumsRefresh,
    invoke_cli,
    real_exiftool_runtime,
)
from tests.testkit import (
    file_names,
    make_gallery,
    make_gallery_collection,
    make_timed_album,
    mark_album,
    tree_snapshot,
    write_file,
)

_ONE_DAY = {
    "a": "2024-07-14T12:00:00",
    "b": "2024-07-14T10:00:00",
    "c": "2024-07-14T11:00:00",
    "d": "2024-07-14T13:00:00",
}
"""Four photos, taken in another order than their names'."""


def _invoke(
    album: Path,
    *args: str,
    refresh: RecordingAlbumsRefresh | None = None,
) -> Result:
    return invoke_cli(
        ["album", "split", "-a", str(album), *args],
        runtime=replace(
            WRITTEN_TIMESTAMPS_RUNTIME,
            refresh_albums=refresh or RecordingAlbumsRefresh(),
        ),
    )


def _split(album: Path, *args: str) -> str:
    result = _invoke(album, *args)
    assert result.exit_code == 0, result.output
    return " ".join(result.output.split())


def _refused(album: Path, *args: str) -> str:
    """Check that the split is refused, changing nothing; return the reason."""
    before = tree_snapshot(album.parent)

    result = _invoke(album, *args)

    assert result.exit_code == 1, result.output
    assert tree_snapshot(album.parent) == before
    return " ".join(result.output.split())


def _photos(parent: Path, archive: str = "std-main") -> dict[str, set[str]]:
    """Return the photos each album under *parent* holds in *archive*."""
    return {
        d.name: {Path(n).stem for n in file_names(d / archive / "orig-img")}
        for d in parent.iterdir()
        if d.is_dir() and d.name != ".photree"
    }


class TestAlbumOfOneDay:
    def test_is_cut_by_capture_time_into_numbered_parts(self, tmp_path: Path) -> None:
        album = make_timed_album(
            tmp_path / "2024-07-14 - Trip - Lake @ Paris",
            {"std-main": _ONE_DAY},
        )

        _split(album, "--max-media", "3")

        assert _photos(tmp_path) == {
            "2024-07-14 - 01 - Trip - Lake @ Paris": {"b", "c"},
            "2024-07-14 - 02 - Trip - Lake @ Paris": {"a", "d"},
        }
        assert not (tmp_path / ".photree").exists()

    def test_numbers_go_on_from_its_own(self, tmp_path: Path) -> None:
        make_timed_album(tmp_path / "2024-07-14 - 01 - Dawn", {"std-main": {}})
        write_file(tmp_path / "2024-07-14 - 01 - Dawn/std-main/orig-img/z.jpg")
        album = make_timed_album(
            tmp_path / "2024-07-14 - 02 - Lake",
            {"std-main": _ONE_DAY},
        )

        _split(album, "--max-media", "2")

        assert _photos(tmp_path) == {
            "2024-07-14 - 01 - Dawn": {"z"},
            "2024-07-14 - 02 - Lake": {"b", "c"},
            "2024-07-14 - 03 - Lake": {"a", "d"},
        }

    def test_within_the_maximum_is_left_alone(self, tmp_path: Path) -> None:
        album = make_timed_album(tmp_path / "2024-07-14 - Lake", {"std-main": _ONE_DAY})
        before = tree_snapshot(tmp_path)

        output = _split(album)

        assert "Nothing to split" in output
        assert "holds 4 media (maximum 80)" in output
        assert tree_snapshot(tmp_path) == before

    def test_dry_run_changes_nothing(self, tmp_path: Path) -> None:
        album = make_timed_album(tmp_path / "2024-07-14 - Lake", {"std-main": _ONE_DAY})
        before = tree_snapshot(tmp_path)

        output = _split(album, "--max-media", "2", "-n")

        assert "[dry-run] Would split" in output
        assert "2024-07-14 - 02 - Lake (main: 2)" in output
        assert tree_snapshot(tmp_path) == before

    def test_the_current_directory_can_be_split(
        self,
        tmp_path: Path,
        chdir: Callable[[Path], None],
    ) -> None:
        chdir(make_timed_album(tmp_path / "2024-07-14 - Lake", {"std-main": _ONE_DAY}))

        result = invoke_cli(
            ["album", "split", "--max-media", "2"],
            runtime=replace(
                WRITTEN_TIMESTAMPS_RUNTIME,
                refresh_albums=RecordingAlbumsRefresh(),
            ),
        )

        assert result.exit_code == 0, result.output
        assert set(_photos(tmp_path)) == {
            "2024-07-14 - 01 - Lake",
            "2024-07-14 - 02 - Lake",
        }


class TestAlbumOfSeveralDays:
    def test_is_cut_between_days_and_dated_by_them(self, tmp_path: Path) -> None:
        album = make_timed_album(
            tmp_path / "2024-07-13--2024-07-20 - Trip",
            {
                "std-main": {
                    "a": "2024-07-14T10:00:00",
                    "b": "2024-07-15T10:00:00",
                    "c": "2024-07-16T10:00:00",
                    "d": "2024-07-16T11:00:00",
                },
            },
        )

        _split(album, "--max-media", "2")

        assert _photos(tmp_path) == {
            "2024-07-14--2024-07-15 - Trip": {"a", "b"},
            "2024-07-16 - Trip": {"c", "d"},
        }

    def test_day_over_the_maximum_stays_whole_with_a_warning(
        self,
        tmp_path: Path,
    ) -> None:
        album = make_timed_album(
            tmp_path / "2024-07-13--2024-07-14 - Trip",
            {"std-main": {**_ONE_DAY, "z": "2024-07-13T10:00:00"}},
        )

        output = _split(album, "--max-media", "3")

        assert set(_photos(tmp_path)) == {"2024-07-13 - Trip", "2024-07-14 - Trip"}
        assert "4 media in one day, over the maximum of 3" in output
        assert "2024-07-14 - Trip\" --max-media 3'" in output

    def test_all_on_one_day_is_not_split(self, tmp_path: Path) -> None:
        album = make_timed_album(tmp_path / "2024-07 - Trip", {"std-main": _ONE_DAY})

        output = _split(album, "--max-media", "2")

        assert "Not split" in output
        assert set(_photos(tmp_path)) == {"2024-07 - Trip"}

    def test_time_outside_its_dates_is_placed_at_the_nearest_end(
        self,
        tmp_path: Path,
    ) -> None:
        album = make_timed_album(
            tmp_path / "2024-07-14--2024-07-15 - Trip",
            {
                "std-main": {
                    "a": "2024-07-14T10:00:00",
                    "b": "2024-07-15T10:00:00",
                    "c": "2031-01-01T10:00:00",
                },
            },
        )

        output = _split(album, "--max-media", "2")

        assert _photos(tmp_path) == {
            "2024-07-14 - Trip": {"a"},
            "2024-07-15 - Trip": {"b", "c"},
        }
        assert "outside the album's dates" in output

    def test_parts_go_under_their_own_year_in_a_gallery(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        album = make_timed_album(
            gallery / "albums/2024/2024-12-31--2025-01-01 - Eve",
            {"std-main": {"a": "2024-12-31T23:00:00", "b": "2025-01-01T01:00:00"}},
        )

        _split(album, "--max-media", "1")

        assert _photos(gallery / "albums/2024") == {"2024-12-31 - Eve": {"a"}}
        assert _photos(gallery / "albums/2025") == {"2025-01-01 - Eve": {"b"}}
        shown = gallery.glob("browsable/public/albums/by-year/*/*")
        assert {p.name for p in shown} == {"2024-12-31 - Eve", "2025-01-01 - Eve"}


class TestRefresh:
    @pytest.fixture
    def album(self, tmp_path: Path) -> Path:
        return make_timed_album(tmp_path / "2024-07-14 - Lake", {"std-main": _ONE_DAY})

    def test_outside_a_gallery_each_new_album_is_refreshed(self, album: Path) -> None:
        refresh = RecordingAlbumsRefresh()

        result = _invoke(album, "--max-media", "2", refresh=refresh)

        assert result.exit_code == 0, result.output
        parts = [album.parent / f"2024-07-14 - 0{n} - Lake" for n in (1, 2)]
        assert refresh.refreshed == [tuple(p.resolve() for p in parts)]

    def test_dry_run_refreshes_nothing(self, album: Path) -> None:
        refresh = RecordingAlbumsRefresh()

        result = _invoke(album, "--max-media", "2", "-n", refresh=refresh)

        assert "Would refresh the changed albums" in result.output
        assert refresh.refreshed == []

    def test_skipped_it_names_the_refresh_of_each_album(self, album: Path) -> None:
        refresh = RecordingAlbumsRefresh()

        result = _invoke(
            album,
            "--max-media",
            "2",
            "--no-gallery-refresh",
            refresh=refresh,
        )

        assert result.exit_code == 0, result.output
        assert result.output.count("photree album refresh") == 2
        assert refresh.refreshed == []

    def test_failed_refresh_exits_1_and_keeps_the_split(self, album: Path) -> None:
        refresh = RecordingAlbumsRefresh(succeeds=False)

        result = _invoke(album, "--max-media", "2", refresh=refresh)

        assert result.exit_code == 1
        assert "The changes above were made" in " ".join(result.output.split())
        assert len(list(album.parent.glob("2024-07-14 - 0* - Lake"))) == 2

    def test_real_refresh_outside_albums(self, tmp_path: Path) -> None:
        """In the gallery's directory but not its ``albums/``, faces being off."""
        inbox = make_gallery(tmp_path, faces_enabled=False) / "inbox"
        album = make_timed_album(inbox / "2024-07-14 - Lake", {"std-main": _ONE_DAY})

        result = invoke_cli(
            ["album", "split", "-a", str(album), "--max-media", "2"],
            runtime=WRITTEN_TIMESTAMPS_RUNTIME,
        )

        assert result.exit_code == 0, result.output
        images = [
            media.media_sources[DEFAULT_MEDIA_SOURCE].images
            for part in sorted(inbox.glob("2024-07-14 - *"))
            if (media := load_media_metadata(part)) is not None
        ]
        assert [set(i.values()) for i in images] == [{"b", "c"}, {"a", "d"}]

    def test_in_a_gallery_the_gallery_refresh_covers_them(self, tmp_path: Path) -> None:
        parent = make_gallery(tmp_path, faces_enabled=False) / "albums/2024"
        album = make_timed_album(parent / "2024-07-14 - Lake", {"std-main": _ONE_DAY})
        refresh = RecordingAlbumsRefresh()

        assert _invoke(album, "--max-media", "2", refresh=refresh).exit_code == 0
        assert refresh.refreshed == []


class TestMediaSources:
    @pytest.fixture
    def album(self, tmp_path: Path) -> Path:
        """Return an album whose second source has more photos, taken later."""
        return make_timed_album(
            tmp_path / "2024-07-14 - Lake",
            {
                "std-main": {"a": "2024-07-14T10:00:00", "b": "2024-07-14T12:00:00"},
                "std-nelu": {
                    "p": "2024-07-14T11:00:00",
                    "q": "2024-07-14T12:30:00",
                    "r": "2024-07-14T13:00:00",
                    "s": "2024-07-14T14:00:00",
                },
            },
        )

    def _parts(self, parent: Path) -> list[set[str]]:
        main, nelu = _photos(parent), _photos(parent, "std-nelu")
        return [main[name] | nelu[name] for name in sorted(main)]

    def test_main_is_counted_by_default_and_the_other_follows(
        self,
        tmp_path: Path,
        album: Path,
    ) -> None:
        _split(album, "--max-media", "1")

        assert self._parts(tmp_path) == [{"a", "p"}, {"b", "q", "r", "s"}]

    def test_the_source_named_is_counted_and_main_follows(
        self,
        tmp_path: Path,
        album: Path,
    ) -> None:
        _split(album, "--max-media", "2", "--media-source", "nelu")

        assert self._parts(tmp_path) == [{"a", "b", "p", "q"}, {"r", "s"}]
        # Nothing of main is left in the second part: no empty archive either.
        assert not (tmp_path / "2024-07-14 - 02 - Lake/std-main").exists()

    def test_all_are_counted_together(self, tmp_path: Path, album: Path) -> None:
        _split(album, "--max-media", "3", "--all-media-sources")

        assert self._parts(tmp_path) == [{"a", "p", "b"}, {"q", "r", "s"}]

    def test_source_with_nothing_left_in_the_first_part_is_removed_from_it(
        self,
        tmp_path: Path,
    ) -> None:
        album = make_timed_album(
            tmp_path / "2024-07-15 - Peak",
            {
                "std-main": {"a": "2024-07-15T10:00:00", "b": "2024-07-15T12:00:00"},
                "std-nelu": {"p": "2024-07-15T13:00:00"},
            },
        )

        _split(album, "--max-media", "1")

        assert not (tmp_path / "2024-07-15 - 01 - Peak/std-nelu").exists()

    def test_caches_of_a_source_gone_from_the_first_part_go_too(
        self,
        tmp_path: Path,
    ) -> None:
        """Else the gallery would cluster its faces under both albums."""
        parent = make_gallery(tmp_path, faces_enabled=False) / "albums/2024"
        album = make_timed_album(
            parent / "2024-07-15 - Peak",
            {
                "std-main": {"a": "2024-07-15T10:00:00", "b": "2024-07-15T12:00:00"},
                "std-nelu": {"p": "2024-07-15T13:00:00"},
            },
        )
        for name in (DEFAULT_MEDIA_SOURCE, MediaSourceName("nelu")):
            save_face_data(album, name, FaceData.empty())
            save_exif_cache(album, name, ExifCache(version=EXIF_CACHE_VERSION))

        _split(album, "--max-media", "1")

        first = parent / "2024-07-15 - 01 - Peak"
        assert file_names(faces_dir(first)) == {"main.npz"}
        assert file_names(exif_cache_dir(first)) == {"main.yaml"}

    def test_unknown_source_is_refused_naming_those_there(self, album: Path) -> None:
        reason = _refused(album, "--media-source", "bob")

        assert 'no "bob" media source to count. It has: main, nelu' in reason

    def test_album_without_main_is_refused_by_default(self, tmp_path: Path) -> None:
        album = make_timed_album(tmp_path / "2024-07-15 - X", {"std-nelu": _ONE_DAY})

        assert "--all-media-sources" in _refused(album)

    def test_one_source_and_all_exclude_each_other(self, album: Path) -> None:
        result = _invoke(album, "--media-source", "nelu", "--all-media-sources")

        assert result.exit_code == 2
        assert "mutually exclusive" in result.output


class TestFilesAndIds:
    def test_every_variant_of_an_ios_photo_moves_with_it(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Lake"
        write_file(album / "ios-main/orig-img/IMG_0001.HEIC", "2024-07-14T10:00:00")
        moved = {
            "ios-main/orig-img/IMG_0002.HEIC": "2024-07-14T11:00:00",
            "ios-main/orig-img/IMG_0002.AAE": "aae",
            "ios-main/orig-img/IMG_0002.MOV": "live photo",
            "ios-main/edit-img/IMG_E0002.HEIC": "edit",
            "main-img/IMG_E0002.HEIC": "edit",
            "main-jpg/IMG_E0002.jpg": "jpg",
        }
        for path, content in moved.items():
            write_file(album / path, content)
        mark_album(album)
        mark_for_rebuild(album, "main-jpg")

        _split(album, "--max-media", "1")

        second = tmp_path / "2024-07-14 - 02 - Lake"
        found = {str(p.relative_to(second)) for p in second.rglob("IMG_*")}
        assert found == set(moved)
        assert needs_rebuild(second, "main-jpg")

    def test_first_part_keeps_the_album_id_and_media_keep_theirs(
        self,
        tmp_path: Path,
    ) -> None:
        parent = make_gallery(tmp_path, faces_enabled=False) / "albums/2024"
        album = make_timed_album(parent / "2024-07-14 - Lake", {"std-main": _ONE_DAY})
        assert invoke_cli(["album", "refresh", "-a", str(album)]).exit_code == 0
        album_id = load_album_metadata(album)
        media = load_media_metadata(album)
        assert media is not None

        _split(album, "--max-media", "2")

        parts = [parent / f"2024-07-14 - 0{n} - Lake" for n in (1, 2)]
        loaded = [load_media_metadata(p) for p in parts]
        images = [
            m.media_sources[DEFAULT_MEDIA_SOURCE].images
            for m in loaded
            if m is not None
        ]
        assert [set(i.values()) for i in images] == [{"b", "c"}, {"a", "d"}]
        assert images[0] | images[1] == media.media_sources[DEFAULT_MEDIA_SOURCE].images
        assert load_album_metadata(parts[0]) == album_id
        assert load_album_metadata(parts[1]) not in (None, album_id)

    @pytest.mark.parametrize("name", ["location.yaml", "later/notes.txt"])
    def test_each_part_gets_the_curated_files(self, tmp_path: Path, name: str) -> None:
        album = make_timed_album(tmp_path / "2024-07-14 - Lake", {"std-main": _ONE_DAY})
        curated = Path(PHOTREE_DIR) / CURATED_DIR / name
        write_file(album / curated, "# by hand\n")

        _split(album, "--max-media", "2")

        parts = [tmp_path / f"2024-07-14 - 0{n} - Lake" for n in (1, 2)]
        assert [(p / curated).read_text(encoding="utf-8") for p in parts] == [
            "# by hand\n",
            "# by hand\n",
        ]

    def test_manual_collection_lists_the_new_albums(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        album = make_timed_album(
            gallery / "albums/2024/2024-07-14 - Lake",
            {"std-main": _ONE_DAY},
        )
        metadata = load_album_metadata(album)
        assert metadata is not None
        best, _ = make_gallery_collection(gallery, "2024 - Best", albums=[metadata.id])
        smart, _ = make_gallery_collection(
            gallery,
            "2024 - Smart",
            members=CollectionMembers.SMART,
        )

        output = _split(album, "--max-media", "2")

        parts = [album.parent / f"2024-07-14 - 0{n} - Lake" for n in (1, 2)]
        ids = [m.id for p in parts if (m := load_album_metadata(p)) is not None]
        for collection in (best, smart):
            listed = load_collection_metadata(collection)
            assert listed is not None
            assert sorted(listed.albums) == sorted(ids)
        assert "Updated the collections listing them:" in output


class TestRefusals:
    def test_part_number_taken(self, tmp_path: Path) -> None:
        album = make_timed_album(
            tmp_path / "2024-07-14 - 01 - Lake",
            {"std-main": _ONE_DAY},
        )
        make_timed_album(tmp_path / "2024-07-14 - 02 - Peak", {"std-main": _ONE_DAY})

        assert "2024-07-14 - 02 - Peak" in _refused(album, "--max-media", "2")

    def test_target_taken(self, tmp_path: Path) -> None:
        album = make_timed_album(tmp_path / "2024-07-14 - Lake", {"std-main": _ONE_DAY})
        (tmp_path / "2024-07-14 - 02 - Lake").mkdir()

        assert "already exists" in _refused(album, "--max-media", "2")

    def test_no_capture_date(self, tmp_path: Path) -> None:
        album = make_timed_album(
            tmp_path / "2024-07-14 - Lake",
            {"std-main": {"a": "unknown", "b": "unknown"}},
        )

        assert "has a capture date" in _refused(album, "--max-media", "1")

    def test_too_many_parts(self, tmp_path: Path) -> None:
        album = make_timed_album(
            tmp_path / "2024-07-14 - 98 - Lake",
            {"std-main": _ONE_DAY},
        )

        assert "above 99" in _refused(album, "--max-media", "1")

    def test_not_an_album(self, tmp_path: Path) -> None:
        (tmp_path / "2024-07-14 - Lake").mkdir()

        assert "is not an album" in _refused(tmp_path / "2024-07-14 - Lake")

    def test_invalid_name(self, tmp_path: Path) -> None:
        album = make_timed_album(tmp_path / "Lake", {"std-main": _ONE_DAY})

        assert 'Invalid album name "Lake"' in _refused(album)


class TestUndatedMedia:
    def test_photo_without_a_date_stays_beside_its_neighbour(
        self,
        tmp_path: Path,
    ) -> None:
        album = make_timed_album(
            tmp_path / "2024-07-14 - Lake",
            {
                "std-main": {
                    "a": "2024-07-14T10:00:00",
                    "b": "unknown",
                    "c": "2024-07-14T11:00:00",
                    "d": "2024-07-14T12:00:00",
                },
            },
        )

        output = _split(album, "--max-media", "2")

        assert _photos(tmp_path) == {
            "2024-07-14 - 01 - Lake": {"a", "b"},
            "2024-07-14 - 02 - Lake": {"c", "d"},
        }
        assert "No capture date, placed beside the photo before it: main: 1" in output


@pytest.mark.skipif(shutil.which("exiftool") is None, reason="exiftool not installed")
def test_split_reads_real_exif_dates(tmp_path: Path) -> None:
    album = tmp_path / "2024-07-14 - Lake"
    archive = album / "std-main/orig-img"
    archive.mkdir(parents=True)
    for stem, hour in (("a", 12), ("b", 10), ("c", 11)):
        photo = archive / f"{stem}.jpg"
        cv2.imwrite(str(photo), np.zeros((8, 8, 3), dtype=np.uint8))
        set_exif_date_time([photo], f"2024-07-14T{hour}:00:00")
    mark_album(album)

    result = invoke_cli(
        ["album", "split", "-a", str(album), "--max-media", "2"],
        runtime=replace(
            real_exiftool_runtime(),
            refresh_albums=RecordingAlbumsRefresh(),
        ),
    )

    assert result.exit_code == 0, result.output
    assert _photos(tmp_path) == {
        "2024-07-14 - 01 - Lake": {"b", "c"},
        "2024-07-14 - 02 - Lake": {"a"},
    }
