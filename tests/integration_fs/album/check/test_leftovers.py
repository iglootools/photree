from pathlib import Path

from photree.album.check.leftovers import AlbumLeftoversCheck, check_album_leftovers
from photree.album.store.incomplete import mark_incomplete
from tests.testkit import make_album


class TestCheckAlbumLeftovers:
    def test_album_without_leftovers_passes(self, tmp_path: Path) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")

        result = check_album_leftovers(album)

        assert result == AlbumLeftoversCheck()
        assert result.success

    def test_marked_directories_are_incomplete(self, tmp_path: Path) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")
        mark_incomplete(album, "main-jpg")
        mark_incomplete(album, "main-img")

        result = check_album_leftovers(album)

        assert result.incomplete_dirs == ("main-img", "main-jpg")
        assert not result.success

    def test_mark_of_a_directory_no_media_source_owns_is_reported(
        self,
        tmp_path: Path,
    ) -> None:
        """The next refresh drops it, so it still says that refresh never ran."""
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")
        mark_incomplete(album, "gone-jpg")

        assert check_album_leftovers(album).incomplete_dirs == ("gone-jpg",)
