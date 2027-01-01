from pathlib import Path

from photree.album.check.leftovers import AlbumLeftoversCheck, check_album_leftovers
from photree.album.derived.exif_cache.store import cache_path
from photree.album.derived.faces.store import state_path
from photree.album.staging import ios_import_csv
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE
from photree.album.store.needs_rebuild import mark_for_rebuild
from photree.album.store.protocol import ALBUM_YAML, MEDIA_IDS_DIR
from photree.common.fs import temp_path
from photree.foundation.layout import PHOTREE_DIR
from tests.testkit import make_album, write_file


class TestCheckAlbumLeftovers:
    def test_album_without_leftovers_passes(self, tmp_path: Path) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")

        result = check_album_leftovers(album)

        assert result == AlbumLeftoversCheck()
        assert result.success

    def test_marked_directories_are_to_be_rebuilt(self, tmp_path: Path) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")
        mark_for_rebuild(album, "main-jpg")
        mark_for_rebuild(album, "main-img")

        result = check_album_leftovers(album)

        assert result.dirs_to_rebuild == ("main-img", "main-jpg")
        assert not result.success

    def test_mark_of_a_directory_no_media_source_owns_is_reported(
        self,
        tmp_path: Path,
    ) -> None:
        """The next refresh drops it, so it still says that refresh never ran."""
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")
        mark_for_rebuild(album, "gone-jpg")

        assert check_album_leftovers(album).dirs_to_rebuild == ("gone-jpg",)

    def test_copies_a_killed_import_left_are_a_warning(self, tmp_path: Path) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")
        write_file(album / PHOTREE_DIR / "import-in-progress/std-main/orig-img/x.jpg")

        result = check_album_leftovers(album)

        assert result.interrupted_import == ".photree/import-in-progress"
        assert result.success
        assert result.warning_paths == (".photree/import-in-progress/",)

    def test_temp_files_under_photree_are_a_warning(
        self,
        tmp_path: Path,
    ) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")
        temps = (
            temp_path(album / PHOTREE_DIR / ALBUM_YAML),
            temp_path(album / PHOTREE_DIR / MEDIA_IDS_DIR / "main.yaml"),
            temp_path(cache_path(album, DEFAULT_MEDIA_SOURCE)),
            temp_path(state_path(album, DEFAULT_MEDIA_SOURCE)),
            temp_path(album / PHOTREE_DIR / ios_import_csv(DEFAULT_MEDIA_SOURCE)),
        )
        for temp in temps:
            write_file(temp)

        result = check_album_leftovers(album)

        assert sorted(result.temp_files) == sorted(
            str(temp.relative_to(album)) for temp in temps
        )
        assert result.success
        assert result.has_warnings

    def test_other_temp_files_in_the_album_directory_are_the_users(
        self,
        tmp_path: Path,
    ) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")
        write_file(album / ".notes.txt.tmp")
        write_file(album / f".{ios_import_csv(DEFAULT_MEDIA_SOURCE)}.tmp")

        assert check_album_leftovers(album).temp_files == ()
