import errno
import os
from pathlib import Path

from photree.album.batch.cmd_handler.importer import (
    AlbumFailure,
    ImportFailureStage,
    ImportSkip,
    ImportSkipKind,
    categorize_albums,
    result_failure,
    run_batch_import,
    scan_albums,
    validate_albums,
)
from photree.album.derived.jpeg import JpegConversionFailure
from photree.album.importer.album_import import AlbumImportResult
from photree.album.staging import ios_import_csv, ios_import_dir, std_import_dir
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE, MediaSourceName
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.linking import LinkMode
from photree.foundation.metadata_io import InvalidMetadataError, MetadataErrorKind
from photree.foundation.staging import IMPORT_IN_PROGRESS_DIR
from tests.fakes import noop_convert
from tests.testkit import make_album

SEL_DIR = ios_import_dir(DEFAULT_MEDIA_SOURCE)
SEL_CSV = ios_import_csv(DEFAULT_MEDIA_SOURCE)


def _setup_image_capture_dir(tmp_path: Path, filenames: list[str]) -> Path:
    ic_dir = tmp_path / "image_capture"
    ic_dir.mkdir(exist_ok=True)
    for name in filenames:
        (ic_dir / name).write_text("data")
    return ic_dir


def _setup_album(parent: Path, album_name: str, selection_files: list[str]) -> Path:
    album = parent / album_name
    selection = album / SEL_DIR
    selection.mkdir(parents=True)
    for name in selection_files:
        (selection / name).write_text("data")
    return album


class TestScanAlbums:
    def test_categorizes_albums(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        _setup_album(albums_dir, "has-files", ["IMG_0001.HEIC"])
        (albums_dir / "no-selection").mkdir()
        (albums_dir / "empty-selection" / SEL_DIR).mkdir(parents=True)

        scan = scan_albums(albums_dir)
        assert len(scan.to_import) == 1
        assert len(scan.no_selection) == 1
        assert len(scan.empty_selection) == 1

    def test_finds_albums_at_any_depth(self, tmp_path: Path) -> None:
        """A gallery files its albums under the year: the year is no album."""
        year = tmp_path / "2024"
        year.mkdir()
        staged = _setup_album(year, "2024-07-01 - Trip", ["IMG_0001.HEIC"])
        imported, _ = make_album(year, "2024-07-02 - Done")
        (tmp_path / "notes" / "drafts").mkdir(parents=True)

        scan = scan_albums(tmp_path)

        assert scan.to_import == (staged,)
        assert scan.no_selection == (imported, tmp_path / "notes")


class TestCategorizeAlbums:
    def test_categorizes_explicit_dirs(self, tmp_path: Path) -> None:
        has_files = _setup_album(tmp_path, "has-files", ["IMG_0001.HEIC"])
        no_sel = tmp_path / "no-selection"
        no_sel.mkdir()
        empty_sel = tmp_path / "empty-selection"
        (empty_sel / SEL_DIR).mkdir(parents=True)

        scan = categorize_albums([has_files, no_sel, empty_sel])
        assert len(scan.to_import) == 1
        assert len(scan.no_selection) == 1
        assert len(scan.empty_selection) == 1


class TestValidateAlbums:
    def test_all_valid(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        _setup_album(albums_dir, "2024-07-01 - Trip", ["IMG_0001.HEIC"])
        ic_files = ["IMG_0001.HEIC", "IMG_0001.AAE"]

        scan = scan_albums(albums_dir)
        validations = validate_albums(
            scan.to_import,
            ic_files,
            image_capture_dir=tmp_path / "ic",
        )
        assert len(validations) == 1
        assert all(v.success for v in validations)

    def test_fails_when_selection_has_no_ic_match(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        _setup_album(albums_dir, "2024-07-01 - Trip", ["IMG_9999.HEIC"])
        ic_files = ["IMG_0001.HEIC"]

        scan = scan_albums(albums_dir)
        validations = validate_albums(
            scan.to_import,
            ic_files,
            image_capture_dir=tmp_path / "ic",
        )
        failed = [v for v in validations if not v.success]
        assert len(failed) == 1
        assert failed[0].album_dir.name == "2024-07-01 - Trip"
        assert len(failed[0].errors) >= 1


class TestBatchImport:
    def test_clears_what_an_interrupted_import_left_in_every_album(
        self,
        tmp_path: Path,
    ) -> None:
        # The staged entries of an album may have been removed after an
        # interrupted import: it has nothing left to import, but still the
        # copies the import left behind.
        albums_dir = tmp_path / "albums"
        in_progress = (
            albums_dir / "2024-07-01 - Trip" / PHOTREE_DIR / IMPORT_IN_PROGRESS_DIR
        )
        (in_progress / "ios-main/orig-img").mkdir(parents=True)
        (in_progress / "ios-main/orig-img/IMG_0001.HEIC").write_text("data")

        run_batch_import(
            albums_dir=albums_dir,
            image_capture_dir=_setup_image_capture_dir(tmp_path, []),
            convert_file=noop_convert,
        )

        assert not in_progress.exists()

    def test_imports_albums_with_selection_skips_others(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0001.HEIC", "IMG_0001.AAE", "IMG_0002.HEIC", "IMG_0002.AAE"],
        )
        _setup_album(albums_dir, "2024-07-02 - Paris", ["IMG_0001.HEIC"])
        _setup_album(albums_dir, "2024-07-03 - London", ["IMG_0002.HEIC"])
        (albums_dir / "empty-album").mkdir()
        (albums_dir / "no-photos" / SEL_DIR).mkdir(parents=True)

        result = run_batch_import(
            albums_dir=albums_dir,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert result.imported == 2
        assert result.skipped == 2
        assert (
            albums_dir / "2024-07-02 - Paris" / "ios-main/orig-img" / "IMG_0001.HEIC"
        ).exists()
        assert (
            albums_dir / "2024-07-03 - London" / "ios-main/orig-img" / "IMG_0002.HEIC"
        ).exists()
        assert not (albums_dir / "empty-album" / "ios-main/orig-img").exists()

    def test_each_album_gets_its_own_link_mode(self, tmp_path: Path) -> None:
        """Regression: every album was imported with the first album's link mode."""
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0001.HEIC", "IMG_0001.AAE", "IMG_0002.HEIC", "IMG_0002.AAE"],
        )
        hardlinked = _setup_album(
            tmp_path / "a",
            "2024-07-02 - Paris",
            ["IMG_0001.HEIC"],
        )
        copied = _setup_album(tmp_path / "b", "2024-07-03 - London", ["IMG_0002.HEIC"])
        link_modes = {hardlinked: LinkMode.HARDLINK, copied: LinkMode.COPY}

        result = run_batch_import(
            album_dirs=[hardlinked, copied],
            image_capture_dir=ic_dir,
            link_mode_for=link_modes.__getitem__,
            convert_file=noop_convert,
        )

        assert result.imported == 2
        orig, main = "ios-main/orig-img/IMG_000{}.HEIC", "main-img/IMG_000{}.HEIC"
        assert (hardlinked / main.format(1)).samefile(hardlinked / orig.format(1))
        assert not (copied / main.format(2)).samefile(copied / orig.format(2))

    def test_unresolvable_link_mode_fails_only_its_album(self, tmp_path: Path) -> None:
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0001.HEIC", "IMG_0001.AAE", "IMG_0002.HEIC", "IMG_0002.AAE"],
        )
        broken = _setup_album(tmp_path / "a", "2024-07-02 - Paris", ["IMG_0001.HEIC"])
        healthy = _setup_album(tmp_path / "b", "2024-07-03 - London", ["IMG_0002.HEIC"])

        def link_mode_for(album_dir: Path) -> LinkMode:
            if album_dir == broken:
                raise InvalidMetadataError(
                    album_dir / "gallery.yaml",
                    MetadataErrorKind.NOT_YAML,
                    detail="mapping values are not allowed here",
                )
            return LinkMode.HARDLINK

        errors: list[tuple[str, AlbumFailure]] = []

        result = run_batch_import(
            album_dirs=[broken, healthy],
            image_capture_dir=ic_dir,
            link_mode_for=link_mode_for,
            convert_file=noop_convert,
            on_error=lambda name, failure: errors.append((name, failure)),
        )

        assert result.imported == 1
        assert [f.album_dir for f in result.failed] == [broken]
        assert [(name, f.album_dir) for name, f in errors] == [
            ("2024-07-02 - Paris", broken),
        ]

    def test_dry_run_does_not_modify(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC", "IMG_0001.AAE"])
        _setup_album(albums_dir, "2024-07-01 - Trip", ["IMG_0001.HEIC"])

        result = run_batch_import(
            albums_dir=albums_dir,
            image_capture_dir=ic_dir,
            dry_run=True,
            convert_file=noop_convert,
        )

        assert result.imported == 1
        assert (albums_dir / "2024-07-01 - Trip" / SEL_DIR).exists()
        assert not (albums_dir / "2024-07-01 - Trip" / "ios-main/orig-img").exists()

    def test_empty_parent_dir(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC"])

        result = run_batch_import(
            albums_dir=albums_dir,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert result.imported == 0
        assert result.skipped == 0

    def test_imports_explicit_album_dirs(self, tmp_path: Path) -> None:
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0001.HEIC", "IMG_0001.AAE", "IMG_0002.HEIC", "IMG_0002.AAE"],
        )
        album_a = _setup_album(tmp_path, "2024-07-02 - Paris", ["IMG_0001.HEIC"])
        album_b = _setup_album(tmp_path, "2024-07-03 - London", ["IMG_0002.HEIC"])

        result = run_batch_import(
            album_dirs=[album_a, album_b],
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert result.imported == 2
        assert result.skipped == 0
        assert (album_a / "ios-main/orig-img" / "IMG_0001.HEIC").exists()
        assert (album_b / "ios-main/orig-img" / "IMG_0002.HEIC").exists()

    def test_aborts_all_when_any_album_fails_validation(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC", "IMG_0001.AAE"])
        _setup_album(albums_dir, "2024-07-04 - Valid", ["IMG_0001.HEIC"])
        _setup_album(
            albums_dir,
            "2024-07-05 - Invalid",
            ["IMG_9999.HEIC"],
        )  # no IC match

        validation_errors: list[str] = []
        result = run_batch_import(
            albums_dir=albums_dir,
            image_capture_dir=ic_dir,
            on_validation_error=lambda name, _errs: validation_errors.append(name),
            convert_file=noop_convert,
        )

        assert result.imported == 0
        assert len(validation_errors) == 1
        assert "2024-07-05 - Invalid" in validation_errors
        # The result itself records the refusal, not just the callback.
        assert [v.album_dir.name for v in result.validation_failures] == [
            "2024-07-05 - Invalid",
        ]
        assert not result.success
        # valid album should NOT have been processed either
        assert not (albums_dir / "2024-07-04 - Valid" / "ios-main/orig-img").exists()

    def test_aborts_all_on_naming_or_date_collision(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        ic_dir = _setup_image_capture_dir(
            tmp_path,
            ["IMG_0001.HEIC", "IMG_0001.AAE", "IMG_0002.HEIC", "IMG_0002.AAE"],
        )
        _setup_album(albums_dir, "2024-07-01 - Hike", ["IMG_0001.HEIC"])
        _setup_album(albums_dir, "2024-07-01 - Dinner", ["IMG_0002.HEIC"])
        _setup_album(albums_dir, "2024-07-02 - 01- Beach", ["IMG_0002.HEIC"])

        result = run_batch_import(
            albums_dir=albums_dir,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert result.refused
        assert result.imported == 0
        assert [a.name for a, _ in result.naming_check.naming_errors] == [
            "2024-07-02 - 01- Beach",
        ]
        assert result.naming_check.date_collisions == (
            ("2024-07-01", ("2024-07-01 - Dinner", "2024-07-01 - Hike")),
        )
        assert not (albums_dir / "2024-07-01 - Hike" / "ios-main").exists()

    def test_empty_task_warns_with_descriptive_reason(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC"])
        # std staging dir with files placed directly (not under orig/ or edit/)
        stray = (
            albums_dir
            / "2024-07-01 - Trip"
            / std_import_dir(MediaSourceName("gabriela"))
        )
        stray.mkdir(parents=True)
        (stray / "photo.jpg").write_text("data")
        # album with no staging dir at all
        (albums_dir / "no-tasks").mkdir()

        skips: dict[str, ImportSkip] = {}

        result = run_batch_import(
            albums_dir=albums_dir,
            image_capture_dir=ic_dir,
            on_skipped=skips.__setitem__,
            convert_file=noop_convert,
        )

        assert result.imported == 0
        # Empty staging dir: the offending entry is named
        trip = skips["2024-07-01 - Trip"]
        assert trip.kind is ImportSkipKind.EMPTY_STAGING
        assert [t.name for t in trip.empty_tasks] == ["gabriela"]
        # No staging dir at all
        assert skips["no-tasks"] == ImportSkip(ImportSkipKind.NO_STAGING)


def _setup_album_csv(parent: Path, album_name: str, csv_entries: list[str]) -> Path:
    """Create an album with a to-import.csv file (no to-import/ dir)."""
    album = parent / album_name
    album.mkdir(parents=True)
    (album / SEL_CSV).write_text("\n".join(csv_entries) + "\n")
    return album


class TestCategorizeAlbumsCsv:
    def test_csv_only_album_is_to_import(self, tmp_path: Path) -> None:
        csv_album = _setup_album_csv(tmp_path, "csv-album", ["IMG_0001.HEIC"])
        scan = categorize_albums([csv_album])
        assert len(scan.to_import) == 1
        assert len(scan.no_selection) == 0
        assert len(scan.empty_selection) == 0

    def test_csv_and_dir_album_is_to_import(self, tmp_path: Path) -> None:
        album = _setup_album(tmp_path, "both-album", ["IMG_0001.HEIC"])
        (album / SEL_CSV).write_text("IMG_0002.HEIC\n")
        scan = categorize_albums([album])
        assert len(scan.to_import) == 1


class TestBatchImportCsv:
    def test_batch_imports_csv_album(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC", "IMG_0001.AAE"])
        _setup_album_csv(albums_dir, "2024-07-06 - CSV Trip", ["IMG_0001.HEIC"])

        result = run_batch_import(
            albums_dir=albums_dir,
            image_capture_dir=ic_dir,
            convert_file=noop_convert,
        )

        assert result.imported == 1
        assert (
            albums_dir / "2024-07-06 - CSV Trip" / "ios-main/orig-img" / "IMG_0001.HEIC"
        ).exists()
        assert not (albums_dir / "2024-07-06 - CSV Trip" / SEL_CSV).exists()


def _failing_convert(src: Path, _dst_dir: Path) -> Path | None:
    raise OSError(errno.EIO, os.strerror(errno.EIO), str(src))


class TestBatchImportFailures:
    def test_jpeg_conversion_failure_fails_the_album(self, tmp_path: Path) -> None:
        albums_dir = tmp_path / "albums"
        albums_dir.mkdir()
        ic_dir = _setup_image_capture_dir(tmp_path, ["IMG_0001.HEIC", "IMG_0001.AAE"])
        album = _setup_album(albums_dir, "2024-07-01 - Trip", ["IMG_0001.HEIC"])
        errors: list[tuple[str, AlbumFailure]] = []

        result = run_batch_import(
            albums_dir=albums_dir,
            image_capture_dir=ic_dir,
            convert_file=_failing_convert,
            on_error=lambda name, failure: errors.append((name, failure)),
        )

        assert (result.imported, result.success) == (0, False)
        assert [f.album_dir for f in result.failed] == [album]
        assert result.failed[0].stages == {ImportFailureStage.JPEG}
        assert [name for name, _ in errors] == ["2024-07-01 - Trip"]


class TestResultFailure:
    def test_jpeg_failure_is_a_jpeg_stage_failure(self, tmp_path: Path) -> None:
        jpeg_failures = (
            (
                DEFAULT_MEDIA_SOURCE,
                JpegConversionFailure("IMG_0001.HEIC", OSError("bad")),
            ),
        )

        failure = result_failure(
            tmp_path,
            AlbumImportResult(jpeg_failures=jpeg_failures),
        )

        assert failure is not None
        assert failure.stages == {ImportFailureStage.JPEG}
        assert failure.jpeg_failures == jpeg_failures

    def test_complete_import_is_not_a_failure(self, tmp_path: Path) -> None:
        assert result_failure(tmp_path, AlbumImportResult()) is None
