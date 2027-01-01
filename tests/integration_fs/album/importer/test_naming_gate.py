"""Tests for the light check run before ``album import``."""

from pathlib import Path

from photree.album.importer.naming_gate import check_import_naming
from photree.album.store.protocol import ALBUM_YAML
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.naming import NamingIssueCode


def _existing_album(parent: Path, name: str) -> Path:
    """Create an album ``discover_albums`` finds: metadata plus an archive."""
    album = parent / name
    (album / PHOTREE_DIR).mkdir(parents=True)
    (album / PHOTREE_DIR / ALBUM_YAML).write_text(
        "id: 0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e1\n",
    )
    (album / "ios-main" / "orig-img").mkdir(parents=True)
    return album


def _staged_album(parent: Path, name: str) -> Path:
    album = parent / name
    album.mkdir(parents=True)
    return album


class TestCheckImportNaming:
    def test_valid_album_passes(self, tmp_path: Path) -> None:
        album = _staged_album(tmp_path, "2024-07-01 - Hike")
        assert check_import_naming([album]).success

    def test_reports_naming_issues(self, tmp_path: Path) -> None:
        album = _staged_album(tmp_path, "2024-07-01 - 01- Hike")
        check = check_import_naming([album])
        assert [a for a, _ in check.naming_errors] == [album]

    def test_reports_the_name_of_a_staged_media_source(self, tmp_path: Path) -> None:
        album = _staged_album(tmp_path, "2024-07-01 - Hike")
        (album / "to-import-std-bruno?").mkdir()
        (album / "to-import-ios-nul.csv").touch()

        [(_, issues)] = check_import_naming([album]).naming_errors

        assert [(i.code, i.text) for i in issues] == [
            (NamingIssueCode.UNPORTABLE_CHARACTER, "bruno?"),
            (NamingIssueCode.DEVICE_NAME, "nul"),
        ]

    def test_collision_with_sibling_album(self, tmp_path: Path) -> None:
        _existing_album(tmp_path, "2024-07-01 - Dinner")
        album = _staged_album(tmp_path, "2024-07-01 - Hike")
        check = check_import_naming([album])
        assert [d for d, _ in check.date_collisions] == ["2024-07-01"]

    def test_part_numbers_disambiguate(self, tmp_path: Path) -> None:
        _existing_album(tmp_path, "2024-07-01 - 01 - Dinner")
        album = _staged_album(tmp_path, "2024-07-01 - 02 - Hike")
        assert check_import_naming([album]).success

    def test_ignores_collisions_between_other_siblings(self, tmp_path: Path) -> None:
        _existing_album(tmp_path, "2024-07-01 - Dinner")
        _existing_album(tmp_path, "2024-07-01 - Lunch")
        album = _staged_album(tmp_path, "2024-07-02 - Hike")
        assert check_import_naming([album]).success

    def test_collision_with_an_album_filed_elsewhere_in_the_gallery(
        self,
        tmp_path: Path,
    ) -> None:
        _existing_album(tmp_path / "albums/2024", "2024-07-01 - Dinner")
        album = _staged_album(tmp_path / "albums/misc", "2024-07-01 - Hike")

        check = check_import_naming([album], gallery_of=lambda _: tmp_path)

        assert check.date_collisions == (
            ("2024-07-01", ("2024-07-01 - Hike", "2024-07-01 - Dinner")),
        )

    def test_album_already_in_the_gallery_does_not_collide_with_itself(
        self,
        tmp_path: Path,
    ) -> None:
        album = _existing_album(tmp_path / "albums/2024", "2024-07-01 - Dinner")

        assert check_import_naming([album], gallery_of=lambda _: tmp_path).success

    def test_albums_of_different_galleries_do_not_collide(self, tmp_path: Path) -> None:
        first = _staged_album(tmp_path / "a/albums/2024", "2024-07-01 - Dinner")
        second = _staged_album(tmp_path / "b/albums/2024", "2024-07-01 - Hike")

        check = check_import_naming(
            [first, second],
            gallery_of=lambda album: album.parents[2],
        )

        assert check.success
