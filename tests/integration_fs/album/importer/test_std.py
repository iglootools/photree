"""Tests for std (non-iOS) import: photree.album.importer.std and orchestration."""

from pathlib import Path

import pytest

from photree.album.check.std import DuplicateStem, OrphanEdits
from photree.album.importer.album_import import run_import, validate_album_import
from photree.album.importer.collision import (
    ArchiveCollision,
    ArchiveCollisionErrorKind,
    ImportCollisionError,
)
from photree.album.importer.std import (
    StdNoMediaError,
    StdUnsupportedEntries,
    find_std_collision,
    import_std_source,
    plan_std_source_import,
    validate_std_task,
)
from photree.album.importer.tasks import ImportTask, discover_import_tasks
from photree.album.staging import ios_import_dir, std_import_dir
from photree.album.store.media_source import (
    DEFAULT_MEDIA_SOURCE,
    MediaKey,
    MediaSourceName,
    std_media_source,
)
from photree.common.fs import list_files
from tests.fakes import noop_convert
from tests.testkit import write_file


def _setup_std_staging(
    album: Path,
    name: str,
    *,
    orig: list[str] | None = None,
    edit: list[str] | None = None,
) -> Path:
    staging = album / std_import_dir(MediaSourceName(name))
    for sub, files in (("orig", orig or []), ("edit", edit or [])):
        if files:
            (staging / sub).mkdir(parents=True)
            for f in files:
                (staging / sub / f).write_text("data")
    return staging


def _std_task(album: Path, name: str) -> ImportTask:
    (task,) = [t for t in discover_import_tasks(album) if t.name == name and t.is_std]
    return task


class TestValidateStdTask:
    def test_valid(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_std_staging(album, "nelu", orig=["a.jpg"], edit=["a.jpg"])
        assert validate_std_task(_std_task(album, "nelu")) == ()

    def test_empty_reports_error(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        (album / std_import_dir(MediaSourceName("nelu"))).mkdir(parents=True)
        errors = validate_std_task(_std_task(album, "nelu"))
        assert errors == (StdNoMediaError(),)

    def test_duplicate_stems_rejected(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_std_staging(album, "nelu", orig=["a.jpg", "a.heic"])
        errors = validate_std_task(_std_task(album, "nelu"))
        assert errors == (
            DuplicateStem(directory="orig", stem="a", files=("a.heic", "a.jpg")),
        )

    def test_stems_differing_only_in_case_rejected(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_std_staging(album, "nelu", orig=["Photo.HEIC", "photo.jpg"])
        errors = validate_std_task(_std_task(album, "nelu"))
        assert errors == (
            DuplicateStem(
                directory="orig",
                stem="photo",
                files=("Photo.HEIC", "photo.jpg"),
            ),
        )

    def test_orphan_edit_rejected(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_std_staging(album, "nelu", orig=["a.jpg"], edit=["b.jpg"])
        errors = validate_std_task(_std_task(album, "nelu"))
        assert errors == (OrphanEdits(directory="edit", files=("b.jpg",)),)

    def test_edit_video_of_an_original_image_is_an_orphan(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_std_staging(album, "nelu", orig=["a.jpg"], edit=["a.mov"])
        errors = validate_std_task(_std_task(album, "nelu"))
        assert errors == (OrphanEdits(directory="edit", files=("a.mov",)),)

    def test_edit_with_original_of_another_extension_accepted(
        self,
        tmp_path: Path,
    ) -> None:
        album = tmp_path / "album"
        _setup_std_staging(album, "nelu", orig=["a.heic"], edit=["a.jpg"])
        assert validate_std_task(_std_task(album, "nelu")) == ()

    def test_unsupported_entries_rejected(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        staging = _setup_std_staging(album, "nelu", orig=["x.jpg", "x.CR2", "x.xmp"])
        (staging / "orig" / "sub").mkdir()
        (staging / "orig" / "sub" / "y.jpg").write_text("data")
        (staging / "notes.txt").write_text("data")
        (staging / "extra").mkdir()
        errors = validate_std_task(_std_task(album, "nelu"))
        assert errors == (
            StdUnsupportedEntries(
                ("extra/", "notes.txt", "orig/sub/", "orig/x.CR2", "orig/x.xmp"),
            ),
        )

    def test_hidden_entries_allowed(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        staging = _setup_std_staging(album, "nelu", orig=["a.jpg"])
        (staging / ".DS_Store").write_text("data")
        (staging / "orig" / ".DS_Store").write_text("data")
        assert validate_std_task(_std_task(album, "nelu")) == ()


class TestImportStdSource:
    def test_splits_by_extension(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        album.mkdir()
        _setup_std_staging(
            album,
            "nelu",
            orig=["photo.jpg", "clip.mov"],
            edit=["photo.jpg"],
        )
        ms = std_media_source("nelu")
        result = import_std_source(album, _std_task(album, "nelu"))

        assert result.imported == 3
        assert "photo.jpg" in list_files(album / ms.orig_img_dir)
        assert "clip.mov" in list_files(album / ms.orig_vid_dir)
        assert "photo.jpg" in list_files(album / ms.edit_img_dir)

    def test_consumes_staging_dir_on_success(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        album.mkdir()
        staging = _setup_std_staging(album, "nelu", orig=["a.jpg"])
        import_std_source(album, _std_task(album, "nelu"))
        assert not staging.exists()

    def test_dry_run_leaves_staging_and_archive(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        album.mkdir()
        staging = _setup_std_staging(album, "nelu", orig=["a.jpg"])
        ms = std_media_source("nelu")
        plan_std_source_import(album, _std_task(album, "nelu"))
        assert staging.exists()
        assert not (album / ms.orig_img_dir).exists()

    def test_consumes_staging_dir_holding_hidden_files(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        album.mkdir()
        staging = _setup_std_staging(album, "nelu", orig=["a.jpg"])
        (staging / ".DS_Store").write_text("data")
        (staging / "orig" / ".DS_Store").write_text("data")
        import_std_source(album, _std_task(album, "nelu"))
        assert not staging.exists()

    def test_leaves_files_it_does_not_import(self, tmp_path: Path) -> None:
        # Validation refuses these first; the import must not lose them anyway.
        album = tmp_path / "album"
        album.mkdir()
        staging = _setup_std_staging(album, "nelu", orig=["a.jpg", "a.CR2"])
        (staging / "orig" / "sub").mkdir()
        (staging / "orig" / "sub" / "b.jpg").write_text("data")
        result = import_std_source(album, _std_task(album, "nelu"))
        assert result.imported == 1
        assert not (staging / "orig" / "a.jpg").exists()
        assert (staging / "orig" / "a.CR2").is_file()
        assert (staging / "orig" / "sub" / "b.jpg").is_file()

    def test_collision_guard(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        ms = std_media_source("nelu")
        (album / ms.orig_img_dir).mkdir(parents=True)
        (album / ms.orig_img_dir / "a.jpg").write_text("existing")
        _setup_std_staging(album, "nelu", orig=["a.jpg"])

        assert find_std_collision(album, _std_task(album, "nelu")) == (
            ArchiveCollision(
                ms,
                (MediaKey("a"),),
                ArchiveCollisionErrorKind.CONFLICTING,
            )
        )
        with pytest.raises(ImportCollisionError) as exc_info:
            run_import(
                album_dir=album,
                image_capture_dir=tmp_path / "nonexistent-ic",
                convert_file=noop_convert,
            )
        assert exc_info.value.media_source == ms
        assert exc_info.value.keys == ("a",)
        # Refused before any mutation: the staging dir is still there.
        assert (
            album / std_import_dir(MediaSourceName("nelu")) / "orig" / "a.jpg"
        ).exists()

    def test_collision_ignores_case(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        ms = std_media_source("nelu")
        write_file(album / ms.orig_img_dir / "Photo.HEIC")
        _setup_std_staging(album, "nelu", orig=["photo.jpg"])

        assert find_std_collision(album, _std_task(album, "nelu")) == (
            ArchiveCollision(
                ms,
                (MediaKey("photo"),),
                ArchiveCollisionErrorKind.CONFLICTING,
            )
        )


class TestRunImportStd:
    def test_std_only_import_builds_browsable(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-01-01 - Trip"
        album.mkdir()
        _setup_std_staging(album, "nelu", orig=["photo.jpg"])
        ms = std_media_source("nelu")

        # Std-only import needs no Image Capture dir.
        result = run_import(
            album_dir=album,
            image_capture_dir=tmp_path / "nonexistent-ic",
            convert_file=noop_convert,
        )

        assert len(result.std_results) == 1
        assert (album / ".photree" / "album.yaml").is_file()
        assert "photo.jpg" in list_files(album / ms.img_dir)
        assert not (album / std_import_dir(MediaSourceName("nelu"))).exists()

    def test_mixed_ios_and_std_in_one_run(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-01-01 - Trip"
        album.mkdir()
        sel = album / ios_import_dir(DEFAULT_MEDIA_SOURCE)
        sel.mkdir(parents=True)
        (sel / "IMG_0001.HEIC").write_text("data")
        _setup_std_staging(album, "nelu", orig=["photo.jpg"])

        ic_dir = tmp_path / "ic"
        ic_dir.mkdir()
        (ic_dir / "IMG_0001.HEIC").write_text("data")
        (ic_dir / "IMG_0001.AAE").write_text("data")

        result = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert len(result.ios_results) == 1
        assert len(result.std_results) == 1
        assert (album / "ios-main/orig-img" / "IMG_0001.HEIC").exists()
        assert (album / "std-nelu/orig-img" / "photo.jpg").exists()
        assert "IMG_0001.HEIC" in list_files(album / "main-img")
        assert "photo.jpg" in list_files(album / "nelu-img")

    def test_std_validation_blocks_via_validate_album_import(
        self,
        tmp_path: Path,
    ) -> None:
        album = tmp_path / "album"
        _setup_std_staging(album, "nelu", orig=["a.jpg", "a.heic"])  # dup stems
        validation = validate_album_import(
            album,
            [],
            image_capture_dir=tmp_path / "ic",
        )
        assert not validation.success
        assert [i.media_source for i in validation.errors] == [std_media_source("nelu")]
        assert isinstance(validation.errors[0].detail, DuplicateStem)


class TestInterruptedImportCollision:
    def _imported_then_restaged(self, tmp_path: Path) -> Path:
        """Import a.jpg, then put it back: the import stopped before consuming it."""
        album = tmp_path / "album"
        _setup_std_staging(album, "nelu", orig=["a.jpg"], edit=["a.jpg"])
        run_import(
            album_dir=album,
            image_capture_dir=tmp_path / "nonexistent-ic",
            convert_file=noop_convert,
        )
        _setup_std_staging(album, "nelu", orig=["a.jpg"], edit=["a.jpg"])
        return album

    def test_files_already_in_the_archive_are_already_imported(
        self,
        tmp_path: Path,
    ) -> None:
        album = self._imported_then_restaged(tmp_path)

        assert find_std_collision(album, _std_task(album, "nelu")) == (
            ArchiveCollision(
                std_media_source("nelu"),
                (MediaKey("a"),),
                ArchiveCollisionErrorKind.ALREADY_IMPORTED,
            )
        )

    def test_a_file_differing_from_the_archive_is_a_conflict(
        self,
        tmp_path: Path,
    ) -> None:
        album = self._imported_then_restaged(tmp_path)
        (album / std_import_dir(MediaSourceName("nelu")) / "edit" / "a.jpg").write_text(
            "retouched",
        )

        collision = find_std_collision(album, _std_task(album, "nelu"))

        assert collision is not None
        assert collision.kind == ArchiveCollisionErrorKind.CONFLICTING

    def test_run_import_refuses_an_already_imported_file(
        self,
        tmp_path: Path,
    ) -> None:
        album = self._imported_then_restaged(tmp_path)

        with pytest.raises(ImportCollisionError) as exc_info:
            run_import(
                album_dir=album,
                image_capture_dir=tmp_path / "nonexistent-ic",
                convert_file=noop_convert,
            )

        assert exc_info.value.collision.kind == (
            ArchiveCollisionErrorKind.ALREADY_IMPORTED
        )
        assert (
            album / std_import_dir(MediaSourceName("nelu")) / "orig" / "a.jpg"
        ).is_file()
