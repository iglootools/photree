from pathlib import Path

from photree.album.check.ios import (
    MiscategorizedFile,
    MiscategorizedKind,
    check_ios_media_source_integrity,
    check_miscategorized_files,
    check_videos_in_img_dir,
)
from photree.album.refresh import refresh_album_derived_data
from photree.album.store.media_source import MAIN_MEDIA_SOURCE
from photree.foundation.linking import LinkMode
from tests.fakes import FakeExifTool
from tests.testkit import write_files


class TestCheckMiscategorizedFiles:
    def test_rendered_in_orig_detected(self, tmp_path: Path) -> None:
        orig = tmp_path / "ios-main/orig-img"
        rendered = tmp_path / "ios-main/edit-img"
        orig.mkdir(parents=True)
        rendered.mkdir(parents=True)
        (orig / "IMG_0001.HEIC").write_text("data")
        (orig / "IMG_E0001.HEIC").write_text("data")  # rendered in orig

        warnings = check_miscategorized_files(orig, rendered)

        assert warnings == (
            MiscategorizedFile(
                "IMG_E0001.HEIC",
                "orig-img",
                MiscategorizedKind.EDITED_IN_ORIG,
            ),
        )

    def test_original_in_rendered_detected(self, tmp_path: Path) -> None:
        orig = tmp_path / "ios-main/orig-img"
        rendered = tmp_path / "ios-main/edit-img"
        orig.mkdir(parents=True)
        rendered.mkdir(parents=True)
        (rendered / "IMG_0001.HEIC").write_text("data")  # original in rendered

        warnings = check_miscategorized_files(orig, rendered)

        assert warnings == (
            MiscategorizedFile(
                "IMG_0001.HEIC",
                "edit-img",
                MiscategorizedKind.ORIGINAL_IN_EDIT,
            ),
        )

    def test_no_warnings_when_correct(self, tmp_path: Path) -> None:
        orig = tmp_path / "ios-main/orig-img"
        rendered = tmp_path / "ios-main/edit-img"
        orig.mkdir(parents=True)
        rendered.mkdir(parents=True)
        (orig / "IMG_0001.HEIC").write_text("data")
        (orig / "IMG_0001.AAE").write_text("data")
        (rendered / "IMG_E0001.HEIC").write_text("data")
        (rendered / "IMG_O0001.AAE").write_text("data")

        warnings = check_miscategorized_files(orig, rendered)

        assert warnings == ()

    def test_missing_dirs_are_safe(self, tmp_path: Path) -> None:
        warnings = check_miscategorized_files(
            tmp_path / "ios-main/orig-img",
            tmp_path / "ios-main/edit-img",
        )

        assert warnings == ()


class TestCheckVideosInImgDir:
    def test_lone_video_in_orig_img_is_miscategorized(self, tmp_path: Path) -> None:
        write_files(
            tmp_path / MAIN_MEDIA_SOURCE.orig_img_dir,
            ["IMG_0001.HEIC", "IMG_0001.MOV", "IMG_0002.MOV"],
        )

        found = check_videos_in_img_dir(tmp_path, MAIN_MEDIA_SOURCE)

        assert found == (
            MiscategorizedFile(
                "IMG_0002.MOV",
                "orig-img",
                MiscategorizedKind.VIDEO_IN_IMG,
            ),
        )

    def test_live_photo_video_is_not_miscategorized(self, tmp_path: Path) -> None:
        write_files(
            tmp_path / MAIN_MEDIA_SOURCE.orig_img_dir,
            ["IMG_0001.HEIC", "IMG_0001.MOV"],
        )

        assert check_videos_in_img_dir(tmp_path, MAIN_MEDIA_SOURCE) == ()

    def test_refreshed_album_with_a_lone_video_fails_the_check(
        self,
        tmp_path: Path,
    ) -> None:
        write_files(
            tmp_path / MAIN_MEDIA_SOURCE.orig_img_dir,
            ["IMG_0001.HEIC", "IMG_0002.MOV"],
        )
        refresh_album_derived_data(
            tmp_path,
            link_mode=LinkMode.COPY,
            exiftool=FakeExifTool({}),
        )

        result = check_ios_media_source_integrity(
            tmp_path,
            MAIN_MEDIA_SOURCE,
            link_mode=LinkMode.COPY,
        )

        assert not result.success
        assert [(f.file, f.kind) for f in result.miscategorized] == [
            ("IMG_0002.MOV", MiscategorizedKind.VIDEO_IN_IMG),
        ]
        assert not (tmp_path / MAIN_MEDIA_SOURCE.img_dir / "IMG_0002.MOV").exists()
        assert result.browsable_img.extra == ()
