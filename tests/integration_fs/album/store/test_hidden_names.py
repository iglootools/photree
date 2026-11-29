import shutil
from pathlib import Path

from photree.album.store.hidden_names import (
    StrandedAlbum,
    StrandedAlbumKind,
    find_interrupted_imports,
    find_stranded_albums,
    find_stranded_renames,
    import_staging_dir,
    reimport_backup_dir,
    reimport_staging_dir,
    rename_staging_dir,
)
from tests.testkit import make_gallery, make_gallery_album


def _move(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dst)


class TestFindStrandedAlbums:
    def test_gallery_without_hidden_albums_has_none(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")

        assert find_stranded_albums(gallery) == ()

    def test_album_hidden_by_a_reimport_belongs_back_at_its_name(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        backup = reimport_backup_dir(gallery, album)
        _move(album, backup)

        assert find_stranded_albums(gallery) == (
            StrandedAlbum(StrandedAlbumKind.INTERRUPTED_REIMPORT, backup, album),
        )

    def test_reimport_backup_of_a_live_album_is_a_stale_copy(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        renamed = album.with_name("2024-07-14 - Hike")
        backup = reimport_backup_dir(gallery, album)
        shutil.copytree(album, backup)
        album.rename(renamed)

        assert find_stranded_albums(gallery) == (
            StrandedAlbum(StrandedAlbumKind.STALE_REIMPORT_COPY, backup, renamed),
        )

    def test_album_in_the_rename_staging_area_belongs_back_at_its_name(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        staged = rename_staging_dir(gallery, 0, album)
        _move(album, staged)

        assert find_stranded_albums(gallery) == (
            StrandedAlbum(StrandedAlbumKind.INTERRUPTED_RENAME, staged, album),
        )


class TestFindStrandedRenames:
    def test_finds_staged_albums_under_each_root_only(self, tmp_path: Path) -> None:
        first = rename_staging_dir(tmp_path / "a", 0, tmp_path / "2024 - A")
        second = rename_staging_dir(tmp_path / "b", 3, tmp_path / "2024 - B")
        nested = rename_staging_dir(tmp_path / "a" / "album", 1, tmp_path / "2024 - C")
        for path in (first, second, nested):
            path.mkdir(parents=True)

        found = find_stranded_renames([tmp_path / "a", tmp_path / "b"])

        assert found == (
            StrandedAlbum(
                StrandedAlbumKind.INTERRUPTED_RENAME,
                first,
                tmp_path / "a" / "2024 - A",
            ),
            StrandedAlbum(
                StrandedAlbumKind.INTERRUPTED_RENAME,
                second,
                tmp_path / "b" / "2024 - B",
            ),
        )

    def test_missing_root_has_none(self, tmp_path: Path) -> None:
        assert find_stranded_renames([tmp_path / "gone"]) == ()


class TestFindInterruptedImports:
    def test_finds_the_import_and_reimport_build_dirs(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        imported = import_staging_dir(gallery, album.with_name("2024-08-01 - Beach"))
        reimported = reimport_staging_dir(gallery, album)
        imported.mkdir(parents=True)
        reimported.mkdir(parents=True)

        assert find_interrupted_imports(gallery) == tuple(
            sorted((imported, reimported)),
        )

    def test_reimport_backup_is_not_an_interrupted_import(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        _move(album, reimport_backup_dir(gallery, album))

        assert find_interrupted_imports(gallery) == ()
