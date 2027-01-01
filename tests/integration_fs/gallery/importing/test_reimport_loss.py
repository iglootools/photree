from pathlib import Path

from photree.album.staging import GPS_IMPORT_DIR
from photree.gallery.importing.reimport_loss import (
    ImportedDifference,
    ReimportLoss,
    find_imported_difference,
    find_reimport_loss,
)
from tests.testkit import add_consistent_ios_album, mark_album, write_file


def _make_copies(tmp_path: Path) -> tuple[Path, Path]:
    """Return a source album and an identical gallery copy."""
    source, existing = tmp_path / "source", tmp_path / "existing"
    for album in (source, existing):
        add_consistent_ios_album(album)
        mark_album(album)
    return source, existing


class TestFindReimportLoss:
    def test_identical_albums_lose_nothing(self, tmp_path: Path) -> None:
        assert find_reimport_loss(*_make_copies(tmp_path)) is None

    def test_added_source_files_lose_nothing(self, tmp_path: Path) -> None:
        source, existing = _make_copies(tmp_path)
        write_file(source / "ios-main/orig-img/IMG_0009.HEIC")

        assert find_reimport_loss(source, existing) is None

    def test_recording_still_staged_in_the_gallery_is_deleted(
        self,
        tmp_path: Path,
    ) -> None:
        source, existing = _make_copies(tmp_path)
        staged = Path(GPS_IMPORT_DIR, "lake.gpx")
        write_file(existing / staged)

        loss = find_reimport_loss(source, existing)

        assert loss is not None
        assert loss.deleted == (staged,)

    def test_file_only_in_the_gallery_is_deleted(self, tmp_path: Path) -> None:
        source, existing = _make_copies(tmp_path)
        write_file(existing / "ios-main/orig-img/IMG_0009.HEIC")
        write_file(existing / "notes.txt")

        assert find_reimport_loss(source, existing) == ReimportLoss(
            source=source,
            existing=existing,
            deleted=(Path("ios-main/orig-img/IMG_0009.HEIC"), Path("notes.txt")),
            replaced=(),
        )

    def test_same_size_different_content_is_replaced(self, tmp_path: Path) -> None:
        source, existing = _make_copies(tmp_path)
        original = Path("ios-main/orig-img/IMG_0001.HEIC")
        write_file(source / original, "date-1")
        write_file(existing / original, "date-2")

        loss = find_reimport_loss(source, existing)

        assert loss is not None
        assert loss.deleted == ()
        assert loss.replaced == (original,)

    def test_derived_and_hidden_files_are_ignored(self, tmp_path: Path) -> None:
        source, existing = _make_copies(tmp_path)
        write_file(existing / "main-jpg/IMG_0009.jpg")
        write_file(existing / ".photree/cache/exif/main.yaml")
        write_file(existing / "ios-main/.DS_Store")

        assert find_reimport_loss(source, existing) is None

    def test_album_with_a_media_source_conflict_is_compared(
        self,
        tmp_path: Path,
    ) -> None:
        """A reimport is how such an album gets repaired: it must not crash."""
        source, existing = _make_copies(tmp_path)
        write_file(existing / "std-main/orig-img/photo.jpg")

        loss = find_reimport_loss(source, existing)

        assert loss is not None
        assert loss.deleted == (Path("std-main/orig-img/photo.jpg"),)


class TestFindImportedDifference:
    def test_identical_albums_do_not_differ(self, tmp_path: Path) -> None:
        source, existing = _make_copies(tmp_path)
        write_file(source / "main-jpg/IMG_0009.jpg")
        write_file(existing / ".photree/cache/exif/main.yaml")

        assert find_imported_difference(source, existing) is None

    def test_reports_each_side_and_changed_content(self, tmp_path: Path) -> None:
        source, existing = _make_copies(tmp_path)
        write_file(source / "std-nelu/orig-img/a.jpg")
        write_file(existing / "notes.txt")
        original = Path("ios-main/orig-img/IMG_0001.HEIC")
        write_file(source / original, "date-1")
        write_file(existing / original, "date-2")

        write_file(source / GPS_IMPORT_DIR / "lake.gpx")

        assert find_imported_difference(source, existing) == ImportedDifference(
            source=source,
            existing=existing,
            only_in_source=(Path("std-nelu/orig-img/a.jpg"),),
            only_in_gallery=(Path("notes.txt"),),
            changed=(original,),
        )
