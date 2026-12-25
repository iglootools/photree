from pathlib import Path

import pytest

from photree.album.exporter.settings import resolve_export_settings
from photree.album.exporter.single import (
    ExportedAlbumType,
    compute_target_dir,
    export_album,
    plan_export,
)
from photree.album.store.media_source import MAIN_MEDIA_SOURCE, std_media_source
from photree.album.store.needs_rebuild import mark_for_rebuild
from photree.album.store.protocol import CURATED_DIR
from photree.config import ConfigError, ConfigErrorKind
from photree.dates import DatePrefixError, DatePrefixKind
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.linking import LinkMode
from photree.foundation.share_layout import AlbumShareLayout, ShareDirectoryLayout
from tests.testkit import file_names, mark_album, write_files


def _setup_ios_album(album_dir: Path) -> Path:
    write_files(
        album_dir / MAIN_MEDIA_SOURCE.orig_img_dir,
        ["IMG_0001.HEIC", "IMG_0002.HEIC"],
    )
    write_files(album_dir / MAIN_MEDIA_SOURCE.edit_img_dir, ["IMG_E0001.HEIC"])
    write_files(
        album_dir / MAIN_MEDIA_SOURCE.img_dir,
        ["IMG_E0001.HEIC", "IMG_0002.HEIC"],
    )
    write_files(
        album_dir / MAIN_MEDIA_SOURCE.jpg_dir,
        ["IMG_E0001.JPEG", "IMG_0002.JPEG"],
    )
    write_files(album_dir / MAIN_MEDIA_SOURCE.orig_vid_dir, ["IMG_0010.MOV"])
    write_files(album_dir / MAIN_MEDIA_SOURCE.edit_vid_dir, ["IMG_E0010.MOV"])
    write_files(album_dir / MAIN_MEDIA_SOURCE.vid_dir, ["IMG_E0010.MOV"])
    return album_dir


class TestComputeTargetDir:
    def test_flat_layout(self) -> None:
        result = compute_target_dir(
            Path("/share"),
            "my-album",
            ShareDirectoryLayout.FLAT,
        )
        assert result == Path("/share/my-album")

    def test_albums_layout(self) -> None:
        result = compute_target_dir(
            Path("/share"),
            "2024-06-15 - Vacation",
            ShareDirectoryLayout.ALBUMS,
        )
        assert result == Path("/share/2024/2024-06-15 - Vacation")

    def test_albums_layout_various_years(self) -> None:
        assert compute_target_dir(
            Path("/share"),
            "2020-12-25 - Christmas",
            ShareDirectoryLayout.ALBUMS,
        ) == Path("/share/2020/2020-12-25 - Christmas")

    def test_albums_layout_invalid_name_raises(self) -> None:
        with pytest.raises(DatePrefixError) as info:
            compute_target_dir(Path("/share"), "no-date", ShareDirectoryLayout.ALBUMS)
        assert info.value.kind is DatePrefixKind.YEAR
        assert info.value.name == "no-date"

    def test_by_month_layout(self) -> None:
        result = compute_target_dir(
            Path("/share"),
            "2024-06-15 - Vacation",
            ShareDirectoryLayout.BY_MONTH,
        )
        assert result == Path("/share/2024-06/2024-06-15 - Vacation")

    def test_by_month_layout_range_uses_start_month(self) -> None:
        assert compute_target_dir(
            Path("/share"),
            "2024-06-15--2024-07-17 - Trip",
            ShareDirectoryLayout.BY_MONTH,
        ) == Path("/share/2024-06/2024-06-15--2024-07-17 - Trip")

    def test_by_month_layout_invalid_name_raises(self) -> None:
        with pytest.raises(DatePrefixError) as info:
            compute_target_dir(Path("/share"), "no-date", ShareDirectoryLayout.BY_MONTH)
        assert info.value.kind is DatePrefixKind.MONTH
        assert info.value.name == "no-date"


class TestExportOtherAlbum:
    def test_copies_all_files(self, tmp_path: Path) -> None:
        album_dir = tmp_path / "my-album"
        write_files(album_dir, ["photo1.jpg", "photo2.jpg", "video.mov"])
        target = tmp_path / "share" / "my-album"

        result = export_album(album_dir, target)

        assert result.album_name == "my-album"
        # A directory without a media source is exported as-is, not as "std".
        assert result.album_type == ExportedAlbumType.PLAIN
        assert result.files_copied == 3
        assert (target / "photo1.jpg").exists()
        assert (target / "photo2.jpg").exists()
        assert (target / "video.mov").exists()

    def test_reexport_counts_only_copied_files(self, tmp_path: Path) -> None:
        album_dir = tmp_path / "my-album"
        write_files(album_dir, ["photo1.jpg", "photo2.jpg"])
        target = tmp_path / "share" / "my-album"
        # Leftover from an earlier export that is no longer in the source.
        write_files(target, ["old.jpg"])

        first = export_album(album_dir, target)
        second = export_album(album_dir, target)

        assert first.files_copied == 2
        assert second.files_copied == 2
        assert (first.files_removed, second.files_removed) == (1, 0)
        assert not (target / "old.jpg").exists()

    def test_copies_nested_directories(self, tmp_path: Path) -> None:
        album_dir = tmp_path / "vacation"
        write_files(album_dir / "sub", ["nested.jpg"])
        write_files(album_dir, ["top.jpg"])
        target = tmp_path / "share" / "vacation"

        result = export_album(album_dir, target)

        assert (target / "top.jpg").exists()
        assert (target / "sub" / "nested.jpg").exists()
        assert result.files_copied == 2

    def test_skips_dotfiles(self, tmp_path: Path) -> None:
        album_dir = tmp_path / "my-album"
        write_files(album_dir, ["photo.jpg"])
        (album_dir / ".hidden").write_text("secret", encoding="utf-8")
        (album_dir / ".photree").mkdir()
        (album_dir / ".photree" / "title.bkp").write_text("backup", encoding="utf-8")
        target = tmp_path / "share" / "my-album"

        result = export_album(album_dir, target)

        assert (target / "photo.jpg").exists()
        assert not (target / ".hidden").exists()
        assert not (target / ".photree").exists()
        assert result.files_copied == 1


class TestExportIosMainJpg:
    def test_exports_jpg_and_vid_only(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"

        result = export_album(
            album_dir,
            target,
            album_layout=AlbumShareLayout.BROWSABLE_JPG,
        )

        assert result.album_type == "ios"
        assert (target / "main-jpg" / "IMG_E0001.JPEG").exists()
        assert (target / "main-jpg" / "IMG_0002.JPEG").exists()
        assert (target / "main-vid" / "IMG_E0010.MOV").exists()
        assert not (target / "main-img").exists()
        assert not (target / MAIN_MEDIA_SOURCE.orig_img_dir).exists()
        assert not (target / MAIN_MEDIA_SOURCE.edit_img_dir).exists()
        assert result.files_copied == 3

    def test_is_the_default_layout(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"

        result = export_album(album_dir, target)

        assert (target / "main-jpg").exists()
        assert (target / "main-vid").exists()
        assert not (target / "main-img").exists()
        assert result.files_copied == 3


class TestExportIosMain:
    def test_strips_browsable_prefix(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"

        result = export_album(
            album_dir,
            target,
            album_layout=AlbumShareLayout.BROWSABLE,
        )

        assert result.album_type == "ios"
        assert (target / "main-img" / "IMG_E0001.HEIC").exists()
        assert (target / "main-img" / "IMG_0002.HEIC").exists()
        assert (target / "main-jpg" / "IMG_E0001.JPEG").exists()
        assert (target / "main-vid" / "IMG_E0010.MOV").exists()
        assert not (target / MAIN_MEDIA_SOURCE.orig_img_dir).exists()
        assert not (target / MAIN_MEDIA_SOURCE.edit_img_dir).exists()
        assert not (target / MAIN_MEDIA_SOURCE.orig_vid_dir).exists()
        assert not (target / MAIN_MEDIA_SOURCE.edit_vid_dir).exists()

    def test_handles_missing_browsable_dirs(self, tmp_path: Path) -> None:
        album_dir = tmp_path / "minimal"
        write_files(album_dir / MAIN_MEDIA_SOURCE.orig_img_dir, ["IMG_0001.HEIC"])
        write_files(album_dir / MAIN_MEDIA_SOURCE.img_dir, ["IMG_0001.HEIC"])
        write_files(album_dir / MAIN_MEDIA_SOURCE.jpg_dir, ["IMG_0001.JPEG"])
        write_files(album_dir / MAIN_MEDIA_SOURCE.orig_vid_dir, ["IMG_0010.MOV"])
        write_files(album_dir / MAIN_MEDIA_SOURCE.vid_dir, ["IMG_0010.MOV"])
        target = tmp_path / "share" / "minimal"

        result = export_album(
            album_dir,
            target,
            album_layout=AlbumShareLayout.BROWSABLE,
        )

        assert (target / "main-img" / "IMG_0001.HEIC").exists()
        assert (target / "main-jpg" / "IMG_0001.JPEG").exists()
        assert (target / "main-vid" / "IMG_0010.MOV").exists()
        assert result.files_copied == 3


class TestExportIosAll:
    def test_copies_orig_rendered_jpeg_and_recreates_browsable(
        self,
        tmp_path: Path,
    ) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"

        result = export_album(
            album_dir,
            target,
            album_layout=AlbumShareLayout.ALL,
            link_mode=LinkMode.COPY,
        )

        assert (target / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0001.HEIC").exists()
        assert (target / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0002.HEIC").exists()
        assert (target / MAIN_MEDIA_SOURCE.orig_vid_dir / "IMG_0010.MOV").exists()
        assert (target / MAIN_MEDIA_SOURCE.edit_img_dir / "IMG_E0001.HEIC").exists()
        assert (target / MAIN_MEDIA_SOURCE.edit_vid_dir / "IMG_E0010.MOV").exists()
        assert (target / MAIN_MEDIA_SOURCE.jpg_dir / "IMG_E0001.JPEG").exists()
        # Rendered is preferred over orig.
        assert (target / MAIN_MEDIA_SOURCE.img_dir / "IMG_E0001.HEIC").exists()
        assert (target / MAIN_MEDIA_SOURCE.img_dir / "IMG_0002.HEIC").exists()
        assert (target / MAIN_MEDIA_SOURCE.vid_dir / "IMG_E0010.MOV").exists()
        assert result.files_copied > 0

    def test_ios_source_leaves_an_mp4_out_of_the_browsable_vid_dir(
        self,
        tmp_path: Path,
    ) -> None:
        # The export rebuilds main-vid/ as refresh does: an iOS source holds
        # only .mov, so the .mp4 is copied with the archive but not linked.
        album_dir = _setup_ios_album(tmp_path / "trip")
        write_files(album_dir / MAIN_MEDIA_SOURCE.orig_vid_dir, ["IMG_0011.MP4"])
        target = tmp_path / "share" / "trip"

        export_album(
            album_dir,
            target,
            album_layout=AlbumShareLayout.ALL,
            link_mode=LinkMode.COPY,
        )

        assert (target / MAIN_MEDIA_SOURCE.orig_vid_dir / "IMG_0011.MP4").exists()
        assert file_names(target / MAIN_MEDIA_SOURCE.vid_dir) == {"IMG_E0010.MOV"}

    def test_browsable_uses_hardlinks_by_default(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"

        export_album(album_dir, target, album_layout=AlbumShareLayout.ALL)

        browsable_file = target / MAIN_MEDIA_SOURCE.img_dir / "IMG_0002.HEIC"
        orig_file = target / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0002.HEIC"
        assert browsable_file.stat().st_ino == orig_file.stat().st_ino

    def test_does_not_export_unmanaged(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        (album_dir / "notes.txt").write_text("my notes", encoding="utf-8")
        (album_dir / "extra-dir").mkdir()
        (album_dir / "extra-dir" / "file.txt").write_text("extra", encoding="utf-8")
        target = tmp_path / "share" / "trip"

        export_album(album_dir, target, album_layout=AlbumShareLayout.ALL)

        assert not (target / "notes.txt").exists()
        assert not (target / "extra-dir").exists()

    def test_copies_album_metadata_without_cache_or_marks(self, tmp_path: Path) -> None:
        """
        The ``all`` layout keeps the album and media IDs, like ``archive``.

        It used to export an empty ``.photree/``, so the exported album lost
        its identity and could not be re-imported as the same album.
        """
        album_dir = _setup_ios_album(tmp_path / "trip")
        _setup_photree_metadata(album_dir)
        target = tmp_path / "share" / "trip"

        export_album(album_dir, target, album_layout=AlbumShareLayout.ALL)

        assert (target / PHOTREE_DIR / "album.yaml").is_file()
        assert (target / PHOTREE_DIR / "media-ids" / "main.yaml").is_file()
        assert not (target / PHOTREE_DIR / "cache").exists()
        assert not (target / PHOTREE_DIR / "needs-rebuild").exists()


class TestCuratedFiles:
    @pytest.mark.parametrize("album_layout", AlbumShareLayout)
    def test_are_never_exported(
        self,
        tmp_path: Path,
        album_layout: AlbumShareLayout,
    ) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        _setup_photree_metadata(album_dir)
        write_files(album_dir / PHOTREE_DIR / CURATED_DIR, ["location.yaml"])
        target = tmp_path / "share" / "trip"

        export_album(album_dir, target, album_layout=album_layout)

        assert not list(target.rglob("location.yaml"))

    def test_one_exported_before_is_removed(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        _setup_photree_metadata(album_dir)
        target = tmp_path / "share" / "trip"
        write_files(target / PHOTREE_DIR / CURATED_DIR, ["location.yaml"])

        export_album(album_dir, target, album_layout=AlbumShareLayout.ALL)

        assert not (target / PHOTREE_DIR / CURATED_DIR).exists()


def _setup_photree_metadata(album_dir: Path) -> None:
    """Create representative .photree metadata, a derived cache dir and a mark."""
    photree = album_dir / PHOTREE_DIR
    mark_album(album_dir)
    write_files(photree / "media-ids", ["main.yaml"])
    # cache/ is derived and must be excluded from the archive layout.
    write_files(photree / "cache" / "exif", ["main.yaml"])
    write_files(photree / "cache" / "faces", ["main.npz"])
    # needs-rebuild/ describes this album's browsable dirs, not the export's.
    mark_for_rebuild(album_dir, MAIN_MEDIA_SOURCE.jpg_dir)


class TestExportIosArchive:
    def test_copies_only_archive_and_metadata(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        _setup_photree_metadata(album_dir)
        target = tmp_path / "share" / "trip"

        result = export_album(album_dir, target, album_layout=AlbumShareLayout.ARCHIVE)

        assert result.album_type == "ios"
        assert (target / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0001.HEIC").exists()
        assert (target / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0002.HEIC").exists()
        assert (target / MAIN_MEDIA_SOURCE.edit_img_dir / "IMG_E0001.HEIC").exists()
        assert (target / MAIN_MEDIA_SOURCE.orig_vid_dir / "IMG_0010.MOV").exists()
        assert (target / MAIN_MEDIA_SOURCE.edit_vid_dir / "IMG_E0010.MOV").exists()
        assert not (target / MAIN_MEDIA_SOURCE.img_dir).exists()
        assert not (target / MAIN_MEDIA_SOURCE.jpg_dir).exists()
        assert not (target / MAIN_MEDIA_SOURCE.vid_dir).exists()

    def test_copies_photree_metadata_excluding_cache_and_marks(
        self,
        tmp_path: Path,
    ) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        _setup_photree_metadata(album_dir)
        target = tmp_path / "share" / "trip"

        export_album(album_dir, target, album_layout=AlbumShareLayout.ARCHIVE)

        assert (target / PHOTREE_DIR / "album.yaml").exists()
        assert (target / PHOTREE_DIR / "media-ids" / "main.yaml").exists()
        assert not (target / PHOTREE_DIR / "cache").exists()
        assert not (target / PHOTREE_DIR / "needs-rebuild").exists()


def _setup_std_source(album_dir: Path, name: str = "dana") -> None:
    """Create a std media source with a real std-{name}/ archive."""
    ms = std_media_source(name)
    write_files(album_dir / ms.orig_img_dir, ["photo1.heic", "photo2.heic"])
    write_files(album_dir / ms.edit_img_dir, ["photo1.heic"])
    write_files(album_dir / ms.orig_vid_dir, ["clip.mov"])
    write_files(album_dir / ms.img_dir, ["photo1.heic", "photo2.heic"])
    write_files(album_dir / ms.jpg_dir, ["photo1.jpg", "photo2.jpg"])


class TestExportStdArchive:
    def test_copies_std_archive_and_drops_derived(self, tmp_path: Path) -> None:
        album_dir = tmp_path / "std-album"
        _setup_std_source(album_dir)
        _setup_photree_metadata(album_dir)
        target = tmp_path / "share" / "std-album"

        result = export_album(album_dir, target, album_layout=AlbumShareLayout.ARCHIVE)

        assert result.album_type == "std"
        assert (target / "std-dana" / "orig-img" / "photo1.heic").exists()
        assert (target / "std-dana" / "edit-img" / "photo1.heic").exists()
        assert (target / "std-dana" / "orig-vid" / "clip.mov").exists()
        assert not (target / "dana-img").exists()
        assert not (target / "dana-jpg").exists()
        assert (target / PHOTREE_DIR / "album.yaml").exists()

    def test_mixed_ios_and_std_sources(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "mixed")
        _setup_std_source(album_dir)
        target = tmp_path / "share" / "mixed"

        export_album(album_dir, target, album_layout=AlbumShareLayout.ARCHIVE)

        assert (target / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0001.HEIC").exists()
        assert not (target / MAIN_MEDIA_SOURCE.jpg_dir).exists()
        assert (target / "std-dana" / "orig-img" / "photo1.heic").exists()
        assert not (target / "dana-jpg").exists()


class TestExportPlainArchive:
    def test_plain_dir_falls_back_to_full_copy(self, tmp_path: Path) -> None:
        album_dir = tmp_path / "loose"
        write_files(album_dir, ["a.jpg", "b.jpg"])
        target = tmp_path / "share" / "loose"

        result = export_album(album_dir, target, album_layout=AlbumShareLayout.ARCHIVE)

        assert (target / "a.jpg").exists()
        assert (target / "b.jpg").exists()
        assert result.files_copied == 2


class TestExplicitConfigIsAlwaysLoaded:
    def test_missing_explicit_config_without_profile_is_an_error(
        self,
        tmp_path: Path,
    ) -> None:
        # Regression: without --profile the config was never read, so a
        # mistyped --config path was silently ignored.
        missing = tmp_path / "nope.toml"
        with pytest.raises(ConfigError) as info:
            resolve_export_settings(
                profile_name=None,
                share_dir=tmp_path,
                share_layout=None,
                album_layout=None,
                link_mode=None,
                config_path=missing,
            )
        assert info.value.kind == ConfigErrorKind.FILE_NOT_FOUND


class TestExportIosAllLivePhotos:
    """The ``all`` layout rebuilds ``{name}-img/`` the way refresh does."""

    def _setup_live_photo_album(self, album_dir: Path) -> Path:
        _setup_ios_album(album_dir)
        write_files(album_dir / MAIN_MEDIA_SOURCE.orig_img_dir, ["IMG_0002.MOV"])
        return album_dir

    def test_places_live_photo_videos_in_the_img_dir(self, tmp_path: Path) -> None:
        album_dir = self._setup_live_photo_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"

        export_album(album_dir, target, album_layout=AlbumShareLayout.ALL)

        assert (target / MAIN_MEDIA_SOURCE.img_dir / "IMG_0002.MOV").is_file()

    def test_dry_run_counts_live_photo_videos(self, tmp_path: Path) -> None:
        album_dir = self._setup_live_photo_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"

        preview = plan_export(
            album_dir,
            target,
            album_layout=AlbumShareLayout.ALL,
        ).result()

        assert preview == export_album(
            album_dir,
            target,
            album_layout=AlbumShareLayout.ALL,
        )


class TestReexportMirrorsTheAlbum:
    """A re-export removes what the album no longer has, whatever the layout."""

    def test_media_deleted_since_is_removed(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"
        export_album(album_dir, target)
        (album_dir / MAIN_MEDIA_SOURCE.jpg_dir / "IMG_0002.JPEG").unlink()

        result = export_album(album_dir, target)

        assert result.files_removed == 1
        assert not (target / MAIN_MEDIA_SOURCE.jpg_dir / "IMG_0002.JPEG").exists()
        assert (target / MAIN_MEDIA_SOURCE.jpg_dir / "IMG_E0001.JPEG").exists()

    def test_all_layout_does_not_rebuild_deleted_media(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"
        export_album(album_dir, target, album_layout=AlbumShareLayout.ALL)
        (album_dir / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0002.HEIC").unlink()
        (album_dir / MAIN_MEDIA_SOURCE.img_dir / "IMG_0002.HEIC").unlink()
        (album_dir / MAIN_MEDIA_SOURCE.jpg_dir / "IMG_0002.JPEG").unlink()

        result = export_album(album_dir, target, album_layout=AlbumShareLayout.ALL)

        # orig-img and main-jpg; main-img is rebuilt, not counted as removed.
        assert result.files_removed == 2
        assert not (target / MAIN_MEDIA_SOURCE.orig_img_dir / "IMG_0002.HEIC").exists()
        assert not (target / MAIN_MEDIA_SOURCE.img_dir / "IMG_0002.HEIC").exists()
        assert (target / MAIN_MEDIA_SOURCE.img_dir / "IMG_E0001.HEIC").exists()

    def test_dirs_the_new_layout_drops_are_removed(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"
        export_album(
            album_dir,
            target,
            album_layout=AlbumShareLayout.ALL,
            link_mode=LinkMode.SYMLINK,
        )

        export_album(album_dir, target, album_layout=AlbumShareLayout.BROWSABLE)

        assert sorted(p.name for p in target.iterdir()) == [
            MAIN_MEDIA_SOURCE.img_dir,
            MAIN_MEDIA_SOURCE.jpg_dir,
            MAIN_MEDIA_SOURCE.vid_dir,
        ]
        # The symlinks the all layout left are replaced by copies.
        browsable = target / MAIN_MEDIA_SOURCE.img_dir / "IMG_0002.HEIC"
        assert not browsable.is_symlink()
        assert browsable.read_text() == "data-IMG_0002.HEIC"

    def test_plain_dir_mirrors_nested_files(self, tmp_path: Path) -> None:
        album_dir = tmp_path / "notes"
        write_files(album_dir / "sub", ["a.txt"])
        write_files(album_dir, ["b.txt"])
        target = tmp_path / "share" / "notes"
        export_album(album_dir, target)
        (album_dir / "sub" / "a.txt").unlink()
        (album_dir / "sub").rmdir()

        result = export_album(album_dir, target)

        assert result.files_removed == 1
        assert sorted(p.name for p in target.iterdir()) == ["b.txt"]


class TestDryRun:
    @pytest.mark.parametrize("album_layout", list(AlbumShareLayout))
    def test_counts_what_the_export_does_without_writing(
        self,
        tmp_path: Path,
        album_layout: AlbumShareLayout,
    ) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        _setup_photree_metadata(album_dir)
        target = tmp_path / "share" / "trip"

        preview = plan_export(album_dir, target, album_layout=album_layout).result()

        assert not target.exists()
        assert preview == export_album(album_dir, target, album_layout=album_layout)

    def test_counts_stale_files_without_removing_them(self, tmp_path: Path) -> None:
        album_dir = _setup_ios_album(tmp_path / "trip")
        target = tmp_path / "share" / "trip"
        export_album(album_dir, target)
        (album_dir / MAIN_MEDIA_SOURCE.jpg_dir / "IMG_0002.JPEG").unlink()

        preview = plan_export(album_dir, target).result()

        assert preview.files_removed == 1
        assert (target / MAIN_MEDIA_SOURCE.jpg_dir / "IMG_0002.JPEG").exists()
