from pathlib import Path

import pytest

from photree.album.importer.album_import import (
    STAGE_REFRESH_DERIVED,
    AlbumImportResult,
    EmptyImageCaptureDirError,
    NoImportTasksError,
    plan_album_import,
    run_import,
    validate_album_import,
)
from photree.album.importer.collision import (
    ArchiveCollision,
    ArchiveCollisionErrorKind,
    ImportCollisionError,
)
from photree.album.importer.image_capture import (
    DedupWarning,
    ValidationErrorKind,
    ValidationWarningKind,
    plan_import,
    validate_import_plan,
)
from photree.album.importer.selection import read_selection_csv
from photree.album.staging import ios_import_csv, ios_import_dir, std_import_dir
from photree.album.store.media_source import (
    DEFAULT_MEDIA_SOURCE,
    MAIN_MEDIA_SOURCE,
    MediaKey,
    MediaSourceName,
    std_media_source,
)
from photree.common.fs import list_files
from photree.foundation.linking import LinkMode
from tests.fakes import noop_convert
from tests.testkit import write_file

SEL_DIR = ios_import_dir(DEFAULT_MEDIA_SOURCE)
SEL_CSV = ios_import_csv(DEFAULT_MEDIA_SOURCE)
STAGE_IMPORT_IOS_MAIN = "import-ios-main"


def _setup_image_capture_dir(tmp_path: Path, filenames: list[str]) -> Path:
    ic_dir = tmp_path / "image_capture"
    ic_dir.mkdir()
    for name in filenames:
        (ic_dir / name).write_text("data")
    return ic_dir


def _setup_album(tmp_path: Path, selection_files: list[str]) -> Path:
    album = tmp_path / "album"
    selection = album / SEL_DIR
    selection.mkdir(parents=True)
    for name in selection_files:
        (selection / name).write_text("data")
    return album


def _setup_album_csv(tmp_path: Path, csv_entries: list[str]) -> Path:
    """Create an album directory with a to-import-ios-main.csv (no dir)."""
    album = tmp_path / "album"
    album.mkdir(parents=True)
    (album / SEL_CSV).write_text("\n".join(csv_entries) + "\n")
    return album


class TestPlanImport:
    def test_matches_image_by_number(self) -> None:
        plan = plan_import(
            ["IMG_0410.HEIC"],
            ["IMG_0410.HEIC", "IMG_0410.AAE", "IMG_E0410.HEIC", "IMG_O0410.AAE"],
        )
        assert len(plan.matches) == 1
        assert plan.unmatched == ()
        m = plan.matches[0]
        assert m.img_number == "0410"
        assert m.media_type == "image"
        assert "IMG_0410.HEIC" in m.orig_files
        assert "IMG_0410.AAE" in m.orig_files
        assert "IMG_E0410.HEIC" in m.rendered_files
        assert "IMG_O0410.AAE" in m.rendered_files

    def test_matches_video_by_number(self) -> None:
        plan = plan_import(
            ["IMG_0115.MOV"],
            ["IMG_0115.MOV", "IMG_E0115.MOV"],
        )
        assert len(plan.matches) == 1
        m = plan.matches[0]
        assert m.media_type == "video"
        assert "IMG_0115.MOV" in m.orig_files
        assert "IMG_E0115.MOV" in m.rendered_files

    def test_jpeg_selection_matches_heic_ic(self) -> None:
        plan = plan_import(
            ["IMG_0410.JPEG"],
            ["IMG_0410.HEIC", "IMG_0410.AAE"],
        )
        assert len(plan.matches) == 1
        assert plan.unmatched == ()
        assert "IMG_0410.HEIC" in plan.matches[0].orig_files

    def test_unmatched_when_no_ic_original(self) -> None:
        plan = plan_import(
            ["IMG_9999.HEIC"],
            ["IMG_0001.HEIC"],
        )
        assert len(plan.matches) == 0
        assert "IMG_9999.HEIC" in plan.unmatched

    def test_non_media_file_is_unmatched(self) -> None:
        plan = plan_import(
            ["notes.txt"],
            ["IMG_0001.HEIC"],
        )
        assert "notes.txt" in plan.unmatched

    def test_video_does_not_match_image_ic_files(self) -> None:
        plan = plan_import(
            ["IMG_0001.MOV"],
            ["IMG_0001.HEIC", "IMG_0001.AAE"],
        )
        assert len(plan.matches) == 0
        assert "IMG_0001.MOV" in plan.unmatched

    def test_image_does_not_match_video_ic_files(self) -> None:
        plan = plan_import(
            ["IMG_0001.HEIC"],
            ["IMG_0001.MOV"],
        )
        assert len(plan.matches) == 0
        assert "IMG_0001.HEIC" in plan.unmatched

    def test_video_accepts_aae_sidecar(self) -> None:
        # AAE sidecars for videos are unconfirmed but accepted
        plan = plan_import(
            ["IMG_0115.MOV"],
            ["IMG_0115.MOV", "IMG_0115.AAE"],
        )
        assert len(plan.matches) == 1
        assert "IMG_0115.AAE" in plan.matches[0].orig_files


class TestValidateImportPlan:
    def test_valid_plan_no_errors(self) -> None:
        plan = plan_import(
            ["IMG_0410.HEIC"],
            ["IMG_0410.HEIC", "IMG_0410.AAE", "IMG_E0410.HEIC", "IMG_O0410.AAE"],
        )
        errors, _warnings = validate_import_plan(plan)
        assert errors == []

    def test_unmatched_selection_file(self) -> None:
        plan = plan_import(["IMG_9999.HEIC"], ["IMG_0001.HEIC"])
        errors, _warnings = validate_import_plan(plan)
        assert len(errors) == 1
        assert errors[0].kind == ValidationErrorKind.NO_MATCHING_ORIGINAL
        assert errors[0].selection_file == "IMG_9999.HEIC"

    def test_rendered_without_sidecar_warns(self) -> None:
        # Apple Photos sometimes omits IMG_O*.AAE for edited images
        # (observed with PNG originals re-rendered to JPG). Warn, don't block.
        plan = plan_import(
            ["IMG_0410.HEIC"],
            ["IMG_0410.HEIC", "IMG_0410.AAE", "IMG_E0410.HEIC"],
        )
        errors, warnings = validate_import_plan(plan)
        assert not errors
        assert [(w.kind, w.file) for w in warnings] == [
            (ValidationWarningKind.MISSING_RENDERED_SIDECAR, "IMG_E0410.HEIC"),
        ]

    def test_rendered_sidecar_without_rendered_media(self) -> None:
        plan = plan_import(
            ["IMG_0410.HEIC"],
            ["IMG_0410.HEIC", "IMG_0410.AAE", "IMG_O0410.AAE"],
        )
        errors, _warnings = validate_import_plan(plan)
        assert [(e.kind, e.files) for e in errors] == [
            (ValidationErrorKind.ORPHAN_RENDERED_SIDECAR, ("IMG_O0410.AAE",)),
        ]

    def test_heic_without_aae_warns(self) -> None:
        plan = plan_import(
            ["IMG_0410.HEIC"],
            ["IMG_0410.HEIC"],
        )
        errors, warnings = validate_import_plan(plan)
        assert not errors
        assert [(w.kind, w.file) for w in warnings] == [
            (ValidationWarningKind.MISSING_ORIGINAL_SIDECAR, "IMG_0410.HEIC"),
        ]

    def test_png_without_aae_is_fine(self) -> None:
        plan = plan_import(
            ["IMG_0073.PNG"],
            ["IMG_0073.PNG"],
        )
        errors, _warnings = validate_import_plan(plan)
        assert errors == []

    def test_heic_and_jpg_originals_of_one_number_are_refused(self) -> None:
        # An AirDropped IMG_0410.JPG next to the iPhone's IMG_0410.HEIC.
        plan = plan_import(
            ["IMG_0410.HEIC"],
            ["IMG_0410.HEIC", "IMG_0410.JPG", "IMG_0410.AAE"],
        )

        errors, _warnings = validate_import_plan(plan)

        assert [(e.kind, e.img_number, sorted(e.files)) for e in errors] == [
            (
                ValidationErrorKind.MULTIPLE_ORIGINALS,
                "0410",
                ["IMG_0410.HEIC", "IMG_0410.JPG"],
            ),
        ]
        assert plan.dedup_warnings == ()

    @pytest.mark.parametrize(
        "originals",
        [
            ["IMG_0410.HEIC", "IMG_0410.PNG"],
            ["IMG_0410.JPG", "IMG_0410.JPEG"],
            ["IMG_0410.HEIC", "IMG_0410.heic"],
            ["IMG_0410.DNG", "IMG_0410.HEIC", "IMG_0410.JPG"],
            ["IMG_0410.DNG", "IMG_0410.PNG"],
        ],
    )
    def test_originals_that_are_not_one_capture_are_refused(
        self,
        originals: list[str],
    ) -> None:
        plan = plan_import(["IMG_0410.HEIC"], originals)

        errors, _warnings = validate_import_plan(plan)

        assert [(e.kind, sorted(e.files)) for e in errors] == [
            (ValidationErrorKind.MULTIPLE_ORIGINALS, sorted(originals)),
        ]
        assert plan.dedup_warnings == ()

    @pytest.mark.parametrize(
        "rendered",
        [
            ["IMG_E0410.JPG", "IMG_E0410.PNG"],
            ["IMG_E0410.DNG", "IMG_E0410.JPG"],
            ["IMG_E0410.HEIC", "IMG_E0410.HEIF"],
            ["IMG_E0410.HEIC", "IMG_E0410.JPG", "IMG_E0410.PNG"],
        ],
    )
    def test_edits_that_are_not_one_capture_are_refused(
        self,
        rendered: list[str],
    ) -> None:
        plan = plan_import(
            ["IMG_0410.HEIC"],
            ["IMG_0410.HEIC", "IMG_0410.AAE", *rendered, "IMG_O0410.AAE"],
        )

        errors, _warnings = validate_import_plan(plan)

        assert [(e.kind, e.img_number, sorted(e.files)) for e in errors] == [
            (ValidationErrorKind.MULTIPLE_RENDERED, "0410", sorted(rendered)),
        ]
        assert plan.dedup_warnings == ()

    def test_several_live_photo_companion_videos_are_refused(self) -> None:
        plan = plan_import(
            ["IMG_0410.HEIC"],
            ["IMG_0410.HEIC", "IMG_0410.MOV", "IMG_0410.mov"],
        )

        errors, _warnings = validate_import_plan(plan)

        assert [(e.kind, e.img_number, sorted(e.files)) for e in errors] == [
            (
                ValidationErrorKind.MULTIPLE_LIVE_PHOTO_COMPANIONS,
                "0410",
                ["IMG_0410.MOV", "IMG_0410.mov"],
            ),
        ]

    def test_colliding_live_photo_companion_images_are_refused(self) -> None:
        plan = plan_import(
            ["IMG_0410.MOV"],
            ["IMG_0410.MOV", "IMG_0410.HEIC", "IMG_0410.JPG"],
        )

        errors, _warnings = validate_import_plan(plan)

        assert [(e.kind, sorted(e.files)) for e in errors] == [
            (
                ValidationErrorKind.MULTIPLE_LIVE_PHOTO_COMPANIONS,
                ["IMG_0410.HEIC", "IMG_0410.JPG"],
            ),
        ]

    def test_colliding_rendered_live_photo_companions_are_refused(self) -> None:
        plan = plan_import(
            ["IMG_0410.MOV"],
            ["IMG_0410.MOV", "IMG_0410.HEIC", "IMG_E0410.JPG", "IMG_E0410.PNG"],
        )

        errors, _warnings = validate_import_plan(plan)

        assert [(e.kind, sorted(e.files)) for e in errors] == [
            (
                ValidationErrorKind.MULTIPLE_RENDERED_LIVE_PHOTO_COMPANIONS,
                ["IMG_E0410.JPG", "IMG_E0410.PNG"],
            ),
        ]

    def test_heic_and_jpg_edits_of_one_number_keep_the_heic(self) -> None:
        plan = plan_import(
            ["IMG_0410.HEIC"],
            [
                "IMG_0410.HEIC",
                "IMG_0410.AAE",
                "IMG_E0410.HEIC",
                "IMG_E0410.JPG",
                "IMG_O0410.AAE",
            ],
        )
        errors, _warnings = validate_import_plan(plan)
        assert not any(e.kind == ValidationErrorKind.MULTIPLE_RENDERED for e in errors)
        assert DedupWarning(
            MediaKey("0410"),
            kept="IMG_E0410.HEIC",
            dropped="IMG_E0410.JPG",
        ) in (plan.dedup_warnings)
        rendered_media = [
            f for f in plan.matches[0].rendered_files if f.endswith((".HEIC", ".JPG"))
        ]
        assert rendered_media == ["IMG_E0410.HEIC"]


class TestPlanImportProRaw:
    def test_matches_dng_by_number(self) -> None:
        plan = plan_import(
            ["IMG_0235.DNG"],
            ["IMG_0235.DNG", "IMG_0235.AAE", "IMG_E0235.JPG", "IMG_O0235.AAE"],
        )
        assert len(plan.matches) == 1
        m = plan.matches[0]
        assert m.media_type == "image"
        assert "IMG_0235.DNG" in m.orig_files
        assert "IMG_0235.AAE" in m.orig_files
        assert "IMG_E0235.JPG" in m.rendered_files
        assert "IMG_O0235.AAE" in m.rendered_files

    def test_jpeg_selection_matches_dng_ic(self) -> None:
        plan = plan_import(
            ["IMG_0235.JPEG"],
            ["IMG_0235.DNG", "IMG_0235.AAE"],
        )
        assert len(plan.matches) == 1
        assert "IMG_0235.DNG" in plan.matches[0].orig_files

    @pytest.mark.parametrize("processed", ["IMG_0235.HEIC", "IMG_0235.JPG"])
    def test_raw_and_processed_originals_of_one_number_keep_the_dng(
        self,
        processed: str,
    ) -> None:
        plan = plan_import(
            ["IMG_0235.DNG"],
            [processed, "IMG_0235.DNG", "IMG_0235.AAE"],
        )

        errors, _warnings = validate_import_plan(plan)

        assert errors == []
        assert plan.dedup_warnings == (
            DedupWarning(MediaKey("0235"), kept="IMG_0235.DNG", dropped=processed),
        )
        orig_media = [f for f in plan.matches[0].orig_files if f != "IMG_0235.AAE"]
        assert orig_media == ["IMG_0235.DNG"]


class TestRunImport:
    def test_copies_orig_and_rendered_images(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0410.HEIC"])
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            [
                "IMG_0410.HEIC",
                "IMG_0410.AAE",
                "IMG_E0410.HEIC",
                "IMG_O0410.AAE",
            ],
        )

        result = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert isinstance(result, AlbumImportResult)
        assert result.unprocessed == ()
        assert (album / "ios-main/orig-img" / "IMG_0410.HEIC").exists()
        assert (album / "ios-main/orig-img" / "IMG_0410.AAE").exists()
        assert (album / "ios-main/edit-img" / "IMG_E0410.HEIC").exists()
        assert (album / "ios-main/edit-img" / "IMG_O0410.AAE").exists()
        # browsable should have rendered version (not orig)
        assert (album / "main-img" / "IMG_E0410.HEIC").exists()
        assert not (album / "main-img" / "IMG_0410.HEIC").exists()

    def test_browsable_falls_back_to_orig_when_no_rendered(
        self,
        tmp_path: Path,
    ) -> None:
        album = _setup_album(tmp_path, ["IMG_0100.HEIC"])
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0100.HEIC", "IMG_0100.AAE"],
        )

        result = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )
        assert result.unprocessed == ()
        assert (album / "main-img" / "IMG_0100.HEIC").exists()

    def test_copies_mov_files(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0115.MOV"])
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0115.MOV", "IMG_E0115.MOV"],
        )

        result = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )
        assert result.unprocessed == ()
        assert (album / "ios-main/orig-vid" / "IMG_0115.MOV").exists()
        assert (album / "ios-main/edit-vid" / "IMG_E0115.MOV").exists()
        assert (album / "main-vid" / "IMG_E0115.MOV").exists()

    def test_removes_processed_selection_files(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0001.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC"])

        run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert not (album / SEL_DIR).exists()

    def test_removes_selection_dir_holding_only_hidden_files(
        self,
        tmp_path: Path,
    ) -> None:
        album = _setup_album(tmp_path, ["IMG_0001.HEIC"])
        (album / SEL_DIR / ".DS_Store").write_text("data")
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC"])

        run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert not (album / SEL_DIR).exists()

    def test_keeps_empty_dirs_outside_its_staging_entries(
        self,
        tmp_path: Path,
    ) -> None:
        album = _setup_album(tmp_path, ["IMG_0001.HEIC"])
        kept = [album / "ios-main/edit-img", album / "notes", album / ".photree/x"]
        for directory in kept:
            directory.mkdir(parents=True)
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC"])

        run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert all(directory.is_dir() for directory in kept)

    def test_dry_run_does_not_modify(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0001.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC"])

        plan_album_import(album_dir=album, image_capture_dir=ic_dir)

        assert (album / SEL_DIR).exists()
        assert not (album / "ios-main/orig-img").exists()

    def test_error_when_no_import_tasks(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        album.mkdir(parents=True)
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC"])

        with pytest.raises(NoImportTasksError) as exc_info:
            run_import(
                album_dir=album,
                image_capture_dir=ic_dir,
                convert_file=noop_convert,
            )
        assert exc_info.value.album_dir == album

    def test_error_when_image_capture_empty(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0001.HEIC"])
        ic_dir = tmp_path / "image_capture"
        ic_dir.mkdir()

        with pytest.raises(EmptyImageCaptureDirError) as exc_info:
            run_import(
                album_dir=album,
                image_capture_dir=ic_dir,
                convert_file=noop_convert,
            )
        assert exc_info.value.image_capture_dir == ic_dir

    def test_only_imports_files_matching_selection(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0001.HEIC"])
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0001.HEIC", "IMG_0002.HEIC", "IMG_0003.HEIC"],
        )

        run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert (album / "ios-main/orig-img" / "IMG_0001.HEIC").exists()
        assert not (album / "ios-main/orig-img" / "IMG_0002.HEIC").exists()
        assert not (album / "ios-main/orig-img" / "IMG_0003.HEIC").exists()

    def test_returns_import_result_with_processed(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0001.HEIC", "IMG_0002.MOV"])
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0001.HEIC", "IMG_0002.MOV"],
        )

        result = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert "IMG_0001.HEIC" in result.processed
        assert "IMG_0002.MOV" in result.processed
        assert result.unprocessed == ()

    def test_stage_callbacks_called_in_order(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0001.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC", "IMG_0001.AAE"])

        stages: list[tuple[str, str]] = []
        run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
            on_stage_start=lambda s: stages.append(("start", s)),
            on_stage_end=lambda s: stages.append(("end", s)),
        )

        assert stages == [
            ("start", STAGE_IMPORT_IOS_MAIN),
            ("end", STAGE_IMPORT_IOS_MAIN),
            ("start", STAGE_REFRESH_DERIVED),
            ("end", STAGE_REFRESH_DERIVED),
        ]

    def test_refuses_to_overwrite_existing_files(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0410.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0410.HEIC", "IMG_0410.AAE"])

        run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        # Re-create selection and IC files for a second import attempt
        (album / SEL_DIR).mkdir(parents=True, exist_ok=True)
        (album / SEL_DIR / "IMG_0410.HEIC").write_text("data")
        round2 = tmp_path / "round2"
        round2.mkdir()
        ic_dir2 = _setup_image_capture_dir(round2, ["IMG_0410.HEIC", "IMG_0410.AAE"])

        with pytest.raises(ImportCollisionError) as exc_info:
            run_import(
                album_dir=album,
                image_capture_dir=ic_dir2,
                convert_file=noop_convert,
            )
        assert exc_info.value.media_source.name == "main"
        assert exc_info.value.keys == ("0410",)


class TestRunImportLinkMode:
    def test_default_creates_hardlinks_in_browsable(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0410.HEIC"])
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0410.HEIC", "IMG_0410.AAE", "IMG_E0410.HEIC", "IMG_O0410.AAE"],
        )

        run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        browsable = album / "main-img" / "IMG_E0410.HEIC"
        rendered = album / "ios-main/edit-img" / "IMG_E0410.HEIC"
        assert browsable.stat().st_ino == rendered.stat().st_ino

        orig = album / "ios-main/orig-img" / "IMG_0410.HEIC"
        ic_file = ic_dir / "IMG_0410.HEIC"
        assert orig.stat().st_ino != ic_file.stat().st_ino

    def test_symlink_mode_creates_symlinks_in_browsable(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0100.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0100.HEIC", "IMG_0100.AAE"])

        run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            link_mode=LinkMode.SYMLINK,
            convert_file=noop_convert,
        )

        browsable = album / "main-img" / "IMG_0100.HEIC"
        assert browsable.is_symlink()
        assert not browsable.readlink().is_absolute()
        assert (
            browsable.resolve()
            == (album / "ios-main/orig-img" / "IMG_0100.HEIC").resolve()
        )

    def test_copy_mode_creates_independent_copies(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0100.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0100.HEIC", "IMG_0100.AAE"])

        run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            link_mode=LinkMode.COPY,
            convert_file=noop_convert,
        )

        browsable = album / "main-img" / "IMG_0100.HEIC"
        orig = album / "ios-main/orig-img" / "IMG_0100.HEIC"
        assert not browsable.is_symlink()
        assert browsable.stat().st_ino != orig.stat().st_ino


class TestRunImportCsv:
    def test_import_from_csv_only(self, tmp_path: Path) -> None:
        album = _setup_album_csv(tmp_path, ["IMG_0410.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0410.HEIC", "IMG_0410.AAE"])

        result = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert result.unprocessed == ()
        assert (album / "ios-main/orig-img" / "IMG_0410.HEIC").exists()
        assert not (album / SEL_CSV).exists()

    def test_import_from_both_sources(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        sel_dir = album / SEL_DIR
        sel_dir.mkdir(parents=True)
        (sel_dir / "IMG_0410.HEIC").write_text("data")
        (album / SEL_CSV).write_text("IMG_0411.HEIC\n")

        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0410.HEIC", "IMG_0410.AAE", "IMG_0411.HEIC", "IMG_0411.AAE"],
        )

        result = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert result.unprocessed == ()
        assert (album / "ios-main/orig-img" / "IMG_0410.HEIC").exists()
        assert (album / "ios-main/orig-img" / "IMG_0411.HEIC").exists()
        assert not (album / SEL_DIR).exists()
        assert not (album / SEL_CSV).exists()

    def test_csv_kept_when_unprocessed(self, tmp_path: Path) -> None:
        """CSV is kept if it has entries that didn't match IC files."""
        album = _setup_album_csv(tmp_path, ["IMG_0410.HEIC", "IMG_9999.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0410.HEIC", "IMG_0410.AAE"])

        # IMG_9999 has no IC match. Rejecting unmatched entries is the CLI layer's
        # job, so run_import itself still imports the matched files.
        run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert (album / "ios-main/orig-img" / "IMG_0410.HEIC").exists()
        # CSV should be kept because IMG_9999.HEIC was not processed, minus
        # the imported row so a re-run does not collide with it.
        assert read_selection_csv(album / SEL_CSV) == ["IMG_9999.HEIC"]

    def test_dedup_across_sources(self, tmp_path: Path) -> None:
        """Same image number in dir and CSV results in single import."""
        album = tmp_path / "album"
        sel_dir = album / SEL_DIR
        sel_dir.mkdir(parents=True)
        (sel_dir / "IMG_0410.JPEG").write_text("data")
        (album / SEL_CSV).write_text("IMG_0410.HEIC\n")

        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0410.HEIC", "IMG_0410.AAE"])

        result = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert result.unprocessed == ()
        assert (album / "ios-main/orig-img" / "IMG_0410.HEIC").exists()
        # Dir entry was used (JPEG), so that file gets cleaned up
        assert not (album / SEL_DIR / "IMG_0410.JPEG").exists()
        # The CSV row names the same number in another format: it was
        # imported too, so the CSV is consumed rather than left behind.
        assert not (album / SEL_CSV).exists()


class TestSelectionCleanupByNumber:
    def test_live_photo_export_is_fully_consumed_and_reimport_works(
        self,
        tmp_path: Path,
    ) -> None:
        """
        A Live Photo exported from Photos yields both the HEIC and the MOV.

        Both entries share one image number, so the merged selection keeps
        only one of them. The other used to be left behind, and the next
        ``album import`` then failed with an archive collision.
        """
        album = _setup_album(tmp_path, ["IMG_0001.HEIC", "IMG_0001.MOV"])
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0001.HEIC", "IMG_0001.MOV", "IMG_0001.AAE", "IMG_0002.HEIC"],
        )

        result = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert result.unprocessed == ()
        assert not (album / SEL_DIR).exists()

        # A follow-up import of another photo must not trip over leftovers.
        (album / SEL_DIR).mkdir()
        (album / SEL_DIR / "IMG_0002.HEIC").write_text("data")
        second = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert second.unprocessed == ()
        assert (album / "ios-main/orig-img" / "IMG_0002.HEIC").exists()

    def test_same_number_in_dir_and_csv_consumes_both(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, ["IMG_0410.HEIC"])
        (album / SEL_CSV).write_text("IMG_0410.JPG\n")
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0410.HEIC", "IMG_0410.AAE"])

        result = run_import(
            album_dir=album,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert result.unprocessed == ()
        assert not (album / SEL_DIR).exists()
        assert not (album / SEL_CSV).exists()


class TestCollisionBeforeMutation:
    def _album_with_colliding_std_task(self, tmp_path: Path) -> tuple[Path, Path]:
        """IOS task ``main`` is clean; std task ``nelu`` collides with its archive."""
        album = _setup_album(tmp_path, ["IMG_0001.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC", "IMG_0001.AAE"])
        nelu = std_media_source("nelu")
        (album / nelu.orig_img_dir).mkdir(parents=True)
        (album / nelu.orig_img_dir / "a.jpg").write_text("existing")
        (album / std_import_dir(MediaSourceName("nelu")) / "orig").mkdir(parents=True)
        (album / std_import_dir(MediaSourceName("nelu")) / "orig" / "a.jpg").write_text(
            "incoming",
        )
        return album, ic_dir

    def test_validation_reports_collision(self, tmp_path: Path) -> None:
        album, ic_dir = self._album_with_colliding_std_task(tmp_path)

        validation = validate_album_import(
            album,
            list_files(ic_dir),
            image_capture_dir=ic_dir,
        )

        assert [i.detail for i in validation.errors] == [
            ArchiveCollision(
                std_media_source("nelu"),
                (MediaKey("a"),),
                ArchiveCollisionErrorKind.CONFLICTING,
            ),
        ]

    def test_run_import_leaves_earlier_task_untouched(self, tmp_path: Path) -> None:
        album, ic_dir = self._album_with_colliding_std_task(tmp_path)

        with pytest.raises(ImportCollisionError) as exc_info:
            run_import(
                album_dir=album,
                image_capture_dir=ic_dir,
                convert_file=noop_convert,
            )

        assert exc_info.value.keys == ("a",)
        # The iOS task ran first in the old code and was left imported.
        assert not (album / "ios-main").exists()
        assert (album / SEL_DIR / "IMG_0001.HEIC").exists()
        assert not (album / ".photree").exists()

    def test_validation_reports_collision_with_an_edit_left_without_original(
        self,
        tmp_path: Path,
    ) -> None:
        album = _setup_album(tmp_path, ["IMG_0001.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC", "IMG_0001.AAE"])
        write_file(album / MAIN_MEDIA_SOURCE.edit_img_dir / "IMG_E0001.HEIC", "edit")

        validation = validate_album_import(
            album,
            list_files(ic_dir),
            image_capture_dir=ic_dir,
        )

        assert [i.detail for i in validation.errors] == [
            ArchiveCollision(
                MAIN_MEDIA_SOURCE,
                (MediaKey("0001"),),
                ArchiveCollisionErrorKind.CONFLICTING,
            ),
        ]


class TestInterruptedImportCollision:
    def _imported_then_restaged(self, tmp_path: Path) -> tuple[Path, Path]:
        """Import IMG_0001, then restage it: the import stopped before consuming it."""
        album = _setup_album(tmp_path, ["IMG_0001.HEIC"])
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC", "IMG_0001.AAE"])
        run_import(album_dir=album, image_capture_dir=ic_dir, convert_file=noop_convert)
        write_file(album / SEL_DIR / "IMG_0001.HEIC")
        return album, ic_dir

    def test_numbers_already_in_the_archive_are_already_imported(
        self,
        tmp_path: Path,
    ) -> None:
        album, ic_dir = self._imported_then_restaged(tmp_path)

        validation = validate_album_import(
            album,
            list_files(ic_dir),
            image_capture_dir=ic_dir,
        )

        assert [i.detail for i in validation.errors] == [
            ArchiveCollision(
                MAIN_MEDIA_SOURCE,
                (MediaKey("0001"),),
                ArchiveCollisionErrorKind.ALREADY_IMPORTED,
            ),
        ]

    def test_an_image_capture_file_differing_from_the_archive_is_a_conflict(
        self,
        tmp_path: Path,
    ) -> None:
        album, ic_dir = self._imported_then_restaged(tmp_path)
        (ic_dir / "IMG_0001.AAE").write_text("another adjustment")

        validation = validate_album_import(
            album,
            list_files(ic_dir),
            image_capture_dir=ic_dir,
        )

        assert [i.detail for i in validation.errors] == [
            ArchiveCollision(
                MAIN_MEDIA_SOURCE,
                (MediaKey("0001"),),
                ArchiveCollisionErrorKind.CONFLICTING,
            ),
        ]
