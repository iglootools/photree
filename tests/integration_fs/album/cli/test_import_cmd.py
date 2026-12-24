"""CLI tests for ``photree album import``: what it prints, and its exit code."""

import errno
import shutil
from pathlib import Path

from photree.album.importer.album_import import AlbumImportResult
from photree.album.importer.archive_copy import IMPORT_IN_PROGRESS_DIR
from photree.album.importer.image_capture import ImportPlan, IosSourceImportResult
from photree.album.store.media_source import std_media_source
from photree.common.sysdeps import SystemDependency
from photree.foundation.layout import PHOTREE_DIR
from tests.fakes import fake_album_runtime, invoke_cli
from tests.testkit import make_gallery, write_file


def _std_staged_album(tmp_path: Path, *files: str) -> Path:
    album = tmp_path / "2024-07-14 - Trip"
    for f in files:
        write_file(album / "to-import-std-nelu/orig" / f)
    return album


def _import(album: Path, source: Path, *flags: str, result: AlbumImportResult) -> str:
    """Run ``album import`` with *result* as the import's outcome; return output."""

    def _run_import(**_: object) -> AlbumImportResult:
        return result

    invoked = invoke_cli(
        ["album", "import", "-a", str(album), "-s", str(source), *flags],
        runtime=fake_album_runtime(*SystemDependency, run_import=_run_import),
    )
    return f"{invoked.exit_code}\n{invoked.output}"


def _unreachable(**_: object) -> AlbumImportResult:
    msg = "the import must be refused before it runs"
    raise AssertionError(msg)


class TestAlbumImport:
    def test_clean_import_exits_zero(self, tmp_path: Path) -> None:
        album = _std_staged_album(tmp_path, "DSC_0001.JPG")
        (tmp_path / "ic").mkdir()

        output = _import(album, tmp_path / "ic", "--force", result=AlbumImportResult())

        assert output.startswith("0\n")
        assert "Import:" in output

    def test_unprocessed_selection_entries_exit_one(self, tmp_path: Path) -> None:
        album = _std_staged_album(tmp_path, "DSC_0001.JPG")
        (tmp_path / "ic").mkdir()
        result = AlbumImportResult(
            ios_results=(
                IosSourceImportResult(
                    media_source_name="main",
                    plan=ImportPlan(matches=(), unmatched=()),
                    processed=frozenset(),
                    unprocessed=("IMG_0001.HEIC",),
                ),
            ),
        )

        output = _import(album, tmp_path / "ic", "--force", result=result)

        assert output.startswith("1\n")
        assert "Remove them before the next import" in output
        assert "- IMG_0001.HEIC" in output

    def test_validation_error_names_its_source_and_stops(self, tmp_path: Path) -> None:
        album = _std_staged_album(tmp_path, "DSC_0001.JPG", "DSC_0001.CR2")
        (tmp_path / "ic").mkdir()

        invoked = invoke_cli(
            ["album", "import", "-a", str(album), "-s", str(tmp_path / "ic")],
            runtime=fake_album_runtime(*SystemDependency, run_import=_unreachable),
        )

        assert invoked.exit_code == 1
        assert "Validation failed for 2024-07-14 - Trip:" in invoked.output
        assert "- [std:nelu] 1 entry(ies) would not be imported: orig/DSC_0001.CR2" in (
            invoked.output
        )
        assert (album / "to-import-std-nelu/orig/DSC_0001.CR2").is_file()

    def test_colliding_originals_refuse_the_import(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Trip"
        write_file(album / "to-import-ios-main/IMG_0410.HEIC")
        write_file(tmp_path / "ic/IMG_0410.HEIC")
        write_file(tmp_path / "ic/IMG_0410.JPG")

        invoked = invoke_cli(
            ["album", "import", "-a", str(album), "-s", str(tmp_path / "ic")],
            runtime=fake_album_runtime(*SystemDependency, run_import=_unreachable),
        )

        assert invoked.exit_code == 1
        assert (
            "expected 1 original media file for number 0410 but found 2: "
            "IMG_0410.HEIC, IMG_0410.JPG"
        ) in " ".join(invoked.output.split())
        assert not (album / "ios-main").exists()

    def test_failed_image_capture_check_points_to_force(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Trip"
        write_file(album / "to-import-ios-main/IMG_0001.HEIC")
        write_file(tmp_path / "ic/notes.txt")
        (tmp_path / "ic/backup").mkdir()

        invoked = invoke_cli(
            ["album", "import", "-a", str(album), "-s", str(tmp_path / "ic")],
            runtime=fake_album_runtime(*SystemDependency, run_import=_unreachable),
        )

        assert invoked.exit_code == 1
        assert "does not look like an Image Capture folder" in invoked.output
        assert "- Found 1 subdirectory(ies): backup." in invoked.output
        assert "--force to the import command" in invoked.output
        assert "Nothing was imported." in invoked.output

    def test_non_utf8_selection_csv_is_named_and_stops(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Trip"
        album.mkdir()
        (album / "to-import-ios-main.csv").write_bytes(
            "IMG_0001.HEIC,Café\n".encode("latin-1"),
        )
        write_file(tmp_path / "ic/IMG_0001.HEIC")

        invoked = invoke_cli(
            ["album", "import", "-a", str(album), "-s", str(tmp_path / "ic")],
            runtime=fake_album_runtime(*SystemDependency, run_import=_unreachable),
        )

        assert invoked.exit_code == 1
        assert "to-import-ios-main.csv: not UTF-8 text (save it as CSV UTF-8)" in (
            invoked.output
        )
        assert "Nothing was imported." in invoked.output


class TestAlbumImportFaces:
    @staticmethod
    def _analyzer_factory_passed(album: Path, source: Path) -> object:
        """Run ``album import``; return the analyzer factory the import got."""
        passed: dict[str, object] = {}

        def _run_import(**kwargs: object) -> AlbumImportResult:
            passed.update(kwargs)
            return AlbumImportResult()

        invoked = invoke_cli(
            ["album", "import", "-a", str(album), "-s", str(source), "--force"],
            runtime=fake_album_runtime(*SystemDependency, run_import=_run_import),
        )
        assert invoked.exit_code == 0, invoked.output
        return passed["analyzer_factory"]

    def test_gallery_with_faces_disabled_skips_face_detection(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        album = _std_staged_album(gallery / "albums" / "2024", "DSC_0001.JPG")
        (tmp_path / "ic").mkdir()

        assert self._analyzer_factory_passed(album, tmp_path / "ic") is None

    def test_album_outside_a_gallery_detects_faces(self, tmp_path: Path) -> None:
        album = _std_staged_album(tmp_path, "DSC_0001.JPG")
        (tmp_path / "ic").mkdir()

        assert self._analyzer_factory_passed(album, tmp_path / "ic") is not None


class TestFilesystemError:
    def test_names_the_file_and_the_command_that_finishes(self, tmp_path: Path) -> None:
        album = _std_staged_album(tmp_path, "DSC_0001.JPG")
        (tmp_path / "ic").mkdir()

        def _fail(**_: object) -> AlbumImportResult:
            raise PermissionError(errno.EACCES, "Permission denied", str(album / "x"))

        invoked = invoke_cli(
            ["album", "import", "-a", str(album), "-s", str(tmp_path / "ic")],
            runtime=fake_album_runtime(*SystemDependency, run_import=_fail),
        )

        assert invoked.exit_code == 1
        output = " ".join(invoked.output.split())
        assert f"stopped: Permission denied: {album / 'x'}" in output
        assert "'photree album import --album-dir" in output

    def test_with_nothing_left_to_import_points_to_the_refresh(
        self,
        tmp_path: Path,
    ) -> None:
        album = _std_staged_album(tmp_path, "DSC_0001.JPG")
        (tmp_path / "ic").mkdir()

        def _fail_once_consumed(**_: object) -> AlbumImportResult:
            shutil.rmtree(album / "to-import-std-nelu")
            raise OSError(errno.ENOSPC, "No space left on device")

        invoked = invoke_cli(
            ["album", "import", "-a", str(album), "-s", str(tmp_path / "ic")],
            runtime=fake_album_runtime(
                *SystemDependency,
                run_import=_fail_once_consumed,
            ),
        )

        assert invoked.exit_code == 1
        assert "'photree album refresh --album-dir" in " ".join(invoked.output.split())


class TestReplace:
    def test_lists_what_it_replaces_first(self, tmp_path: Path) -> None:
        album = _std_staged_album(tmp_path, "DSC_0001.JPG")
        write_file(album / "to-import-std-nelu/edit/DSC_0001.JPG", "second edit")
        write_file(album / "std-nelu/orig-img/DSC_0001.JPG")
        write_file(album / "std-nelu/edit-img/DSC_0001.JPG", "first edit")
        (tmp_path / "ic").mkdir()
        args = ["album", "import", "-a", str(album), "-s", str(tmp_path / "ic")]
        runtime = fake_album_runtime(*SystemDependency, run_import=_unreachable)

        refused = invoke_cli([*args, "-n"], runtime=runtime)
        accepted = invoke_cli([*args, "-n", "--replace"], runtime=runtime)

        assert refused.exit_code == 1
        assert "album import --replace" in " ".join(refused.output.split())
        assert accepted.exit_code == 0, accepted.output
        assert "Would replace 1 file(s) of the archive:" in accepted.output
        assert "std-nelu/edit-img/DSC_0001.JPG" in accepted.output


class TestInterruptedImport:
    def _interrupted(self, tmp_path: Path) -> Path:
        """Build an album whose import copied DSC_0001.JPG, then was killed."""
        album = _std_staged_album(tmp_path, "DSC_0001.JPG")
        write_file(album / std_media_source("nelu").orig_img_dir / "DSC_0001.JPG")
        write_file(
            album / PHOTREE_DIR / IMPORT_IN_PROGRESS_DIR / "std-nelu/orig-img/x.jpg",
        )
        (tmp_path / "ic").mkdir()
        return album

    def test_refusal_says_the_files_are_already_imported(
        self,
        tmp_path: Path,
    ) -> None:
        album = self._interrupted(tmp_path)

        invoked = invoke_cli(
            ["album", "import", "-a", str(album), "-s", str(tmp_path / "ic")],
            runtime=fake_album_runtime(*SystemDependency, run_import=_unreachable),
        )

        assert invoked.exit_code == 1
        assert "already in media source 'nelu', byte for byte: DSC_0001" in (
            invoked.output
        )
        assert "Rename" not in invoked.output
        assert (album / "to-import-std-nelu/orig/DSC_0001.JPG").is_file()

    def test_import_clears_what_the_interrupted_import_left(
        self,
        tmp_path: Path,
    ) -> None:
        album = self._interrupted(tmp_path)

        invoke_cli(
            ["album", "import", "-a", str(album), "-s", str(tmp_path / "ic")],
            runtime=fake_album_runtime(*SystemDependency, run_import=_unreachable),
        )

        assert not (album / PHOTREE_DIR / IMPORT_IN_PROGRESS_DIR).exists()

    def test_dry_run_leaves_what_the_interrupted_import_left(
        self,
        tmp_path: Path,
    ) -> None:
        album = self._interrupted(tmp_path)

        invoke_cli(
            ["album", "import", "-n", "-a", str(album), "-s", str(tmp_path / "ic")],
            runtime=fake_album_runtime(*SystemDependency, run_import=_unreachable),
        )

        assert (album / PHOTREE_DIR / IMPORT_IN_PROGRESS_DIR).is_dir()
