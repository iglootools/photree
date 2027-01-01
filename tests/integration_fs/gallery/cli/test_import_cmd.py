"""
CLI tests for ``gallery import`` / ``gallery import-all``.

These cover the fast control-flow paths (validation gate, skip, clobber,
dry-run) that exit before any real media conversion or face-model loading.
The imports themselves run with a fake derived-data refresh (``_copy_refresh``
copies instead of converting and skips face detection), so neither ``sips``
nor the face model is needed; the importer's own stages are covered at the
function level in ``test_importer.py`` / ``test_reimport.py``.
"""

import os
from pathlib import Path

import pytest
from typer.testing import Result

from photree.album.cli.runtime import AlbumRuntime
from photree.album.faces.failures import FaceFailure, FaceFailureKind, FaceFailureStage
from photree.album.id import generate_album_id
from photree.album.refresh import (
    AlbumRefreshResult,
    RefreshFn,
    refresh_album_derived_data,
)
from photree.album.staging import GPS_IMPORT_DIR
from photree.album.store.curated import activities_path
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE, MediaKey
from photree.album.store.metadata import save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.common.exif import ExifTagReader
from photree.common.sysdeps import SystemDependency
from photree.foundation.linking import LinkMode
from photree.foundation.metadata_io import load_yaml_mapping
from photree.gps_track.id import format_gps_track_external_id
from photree.gps_track.store.discovery import discover_gps_tracks
from photree.gps_track.store.metadata import load_gps_track_metadata
from tests.fakes import copy_convert_single, fake_album_runtime, invoke_cli
from tests.testkit import (
    make_gallery,
    make_gallery_album,
    write_file,
    write_recording,
)


def _copy_refresh(
    album_dir: Path,
    *,
    link_mode: LinkMode,
    max_workers: int | None,
    exiftool: ExifTagReader | None,
    **_converter_and_faces: object,
) -> AlbumRefreshResult:
    """Run the real refresh, copying images instead of converting, with no faces."""
    return refresh_album_derived_data(
        album_dir,
        link_mode=link_mode,
        max_workers=max_workers,
        exiftool=exiftool,
        convert_file=copy_convert_single,
    )


def _refresh_with_face_failure(
    album_dir: Path,
    *,
    link_mode: LinkMode,
    max_workers: int | None,
    exiftool: ExifTagReader | None,
    **_converter_and_faces: object,
) -> AlbumRefreshResult:
    """Refresh as :func:`_copy_refresh` does, then report a failed face detection."""
    _copy_refresh(
        album_dir,
        link_mode=link_mode,
        max_workers=max_workers,
        exiftool=exiftool,
    )
    return AlbumRefreshResult(
        face_failures=(
            (
                DEFAULT_MEDIA_SOURCE,
                FaceFailure(
                    MediaKey("0001"),
                    FaceFailureStage.DETECTION,
                    FaceFailureKind.ERROR,
                    ValueError("model exploded"),
                ),
            ),
        ),
    )


def _skipped_refresh(*_: object, **__: object) -> AlbumRefreshResult:
    """Build no derived data, so the post-import check finds none."""
    return AlbumRefreshResult()


def _runtime_refreshing_with(refresh: RefreshFn) -> AlbumRuntime:
    """Every dependency installed, and *refresh* in place of the real one."""
    return fake_album_runtime(*SystemDependency, refresh=refresh)


def _make_source(base: Path, name: str, *, album_id: str | None = None) -> Path:
    d = base / name
    write_file(d / "ios-main/orig-img/IMG_0001.HEIC")
    if album_id is not None:
        save_album_metadata(d, AlbumMetadata(id=album_id))
    return d


def _place_gallery_album(gallery: Path, name: str, *, album_id: str) -> Path:
    target = gallery / "albums" / name[:4] / name
    write_file(target / "ios-main/orig-img/IMG_0001.HEIC")
    save_album_metadata(target, AlbumMetadata(id=album_id))
    return target


_ROOT_DELETES_ANYWHERE = pytest.mark.skipif(
    os.geteuid() == 0,
    reason="root deletes whatever the permissions",
)


def _reimport_leaving_old_copy(tmp_path: Path, *args: str) -> tuple[Path, Result]:
    """
    Reimport an album whose old gallery copy cannot be deleted.

    Runs ``gallery`` with *args*, then ``-g <gallery> --reimport --force``; the
    source is ``tmp_path/incoming/2024-07-14 - Hiking``. Returns the gallery
    album and the result.
    """
    gallery = make_gallery(tmp_path)
    album_id = generate_album_id()
    album = _place_gallery_album(gallery, "2024-07-14 - Hiking", album_id=album_id)
    # A directory without write permission keeps its files from deletion.
    write_file(album / "locked" / "notes.txt")
    (album / "locked").chmod(0o500)
    _make_source(tmp_path / "incoming", "2024-07-14 - Hiking", album_id=album_id)
    try:
        result = invoke_cli(
            ["gallery", *args, "-g", str(gallery), "--reimport", "--force"],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )
    finally:
        for locked in gallery.rglob("locked"):
            locked.chmod(0o700)
    return album, result


class TestUndeletableOldCopy:
    @_ROOT_DELETES_ANYWHERE
    @pytest.mark.parametrize(
        "command",
        [("import", "-a", "2024-07-14 - Hiking"), ("import-all", "-d", "")],
        ids=lambda command: command[0],
    )
    def test_reimport_succeeds_and_keeps_it_out_of_sight(
        self,
        tmp_path: Path,
        command: tuple[str, str, str],
    ) -> None:
        name, option, source = command
        album, result = _reimport_leaving_old_copy(
            tmp_path,
            name,
            option,
            str(tmp_path / "incoming" / source),
        )

        assert result.exit_code == 0, result.output
        assert (album / "main-img" / "IMG_0001.HEIC").is_file()
        assert not (album / "locked").exists()


class TestValidationGate:
    def test_collision_aborts_batch(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        base = tmp_path / "incoming"
        _make_source(base, "2024-07-14 - Morning")
        _make_source(base, "2024-07-14 - Evening")

        result = invoke_cli(
            ["gallery", "import-all", "-d", str(base), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "date collision on 2024-07-14" in result.output
        assert not (gallery / "albums").exists()

    def test_bad_name_aborts(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        source = _make_source(tmp_path / "src", "not-an-album-name")

        result = invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "not-an-album-name — naming:" in result.output
        assert not (gallery / "albums").exists()


class TestSkip:
    def test_already_imported_is_skipped(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _place_gallery_album(
            gallery,
            "2024-07-14 - Hiking",
            album_id=generate_album_id(),
        )
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")

        result = invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery)],
        )

        assert result.exit_code == 0
        assert "already imported, with the same content" in result.output

    @pytest.mark.parametrize("dry_run", [(), ("--dry-run",)])
    @pytest.mark.parametrize("command", ["import", "import-all"])
    def test_changed_since_the_import_is_refused(
        self,
        tmp_path: Path,
        command: str,
        dry_run: tuple[str, ...],
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        name, album_id = "2024-07-14 - Hiking", generate_album_id()
        album = _place_gallery_album(gallery, name, album_id=album_id)
        source = _make_source(tmp_path / "src", name, album_id=album_id)
        write_file(source / "ios-main/orig-img/IMG_0002.HEIC", "new")

        result = invoke_cli(
            ["gallery", command, "-a", str(source), "-g", str(gallery), *dry_run],
        )

        assert result.exit_code == 1
        assert "ios-main/orig-img/IMG_0002.HEIC" in result.output
        assert "photree gallery import --reimport" in result.output
        assert not (album / "ios-main/orig-img/IMG_0002.HEIC").exists()

    def test_skip_imported_imports_the_others(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        name, album_id = "2024-07-14 - Hiking", generate_album_id()
        album = _place_gallery_album(gallery, name, album_id=album_id)
        source = _make_source(tmp_path / "src", name, album_id=album_id)
        write_file(source / "ios-main/orig-img/IMG_0002.HEIC", "new")
        _make_source(tmp_path / "src", "2024-07-15 - Lake")

        result = invoke_cli(
            [
                *("gallery", "import-all", "-d", str(tmp_path / "src")),
                *("-g", str(gallery), "--skip-imported"),
            ],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )

        assert result.exit_code == 0, result.output
        assert "content not compared" in result.output
        assert not (album / "ios-main/orig-img/IMG_0002.HEIC").exists()
        assert (gallery / "albums/2024/2024-07-15 - Lake").is_dir()

    def test_skip_imported_excludes_reimport(self, tmp_path: Path) -> None:
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")

        result = invoke_cli(
            [
                *("gallery", "import-all", "-a", str(source)),
                *("-g", str(make_gallery(tmp_path)), "--reimport", "--skip-imported"),
            ],
        )

        assert result.exit_code == 2

    @pytest.mark.parametrize("changed", [False, True])
    def test_batch_goes_on_only_past_an_unchanged_album(
        self,
        tmp_path: Path,
        *,
        changed: bool,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        name, album_id = "2024-07-14 - Hiking", generate_album_id()
        _place_gallery_album(gallery, name, album_id=album_id)
        source = _make_source(tmp_path / "src", name, album_id=album_id)
        _make_source(tmp_path / "src", "2024-07-15 - Lake")
        if changed:
            write_file(source / "ios-main/orig-img/IMG_0001.HEIC", "edited")

        result = invoke_cli(
            ["gallery", "import-all", "-d", str(tmp_path / "src"), "-g", str(gallery)],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )

        assert result.exit_code == int(changed), result.output
        placed = (gallery / "albums/2024/2024-07-15 - Lake").exists()
        assert placed is not changed


class TestClobberGuard:
    def test_different_album_same_name_refused(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _place_gallery_album(
            gallery,
            "2024-07-14 - Hiking",
            album_id=generate_album_id(),
        )
        # Source carries a *different* ID than the gallery occupant.
        source = _make_source(
            tmp_path / "src",
            "2024-07-14 - Hiking",
            album_id=generate_album_id(),
        )

        result = invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery), "--reimport"],
        )

        assert result.exit_code == 1
        assert "a different album already occupies" in result.output
        assert "Rename the source album before importing." in result.output

    def test_non_album_directory_at_the_target_refused(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        occupant = gallery / "albums" / "2024" / "2024-07-14 - Hiking"
        write_file(occupant / "notes.txt", "keep me")
        source = _make_source(
            tmp_path / "src",
            "2024-07-14 - Hiking",
            album_id=generate_album_id(),
        )

        result = invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery), "--reimport"],
        )

        assert result.exit_code == 1
        assert "a directory that is not an album (no album.yaml)" in result.output
        assert (occupant / "notes.txt").read_text(encoding="utf-8") == "keep me"


class TestGalleryDuplicateIds:
    def test_source_whose_id_several_gallery_albums_share_is_refused(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        album_id = generate_album_id()
        _place_gallery_album(gallery, "2024-07-14 - Hiking", album_id=album_id)
        _place_gallery_album(gallery, "2024-07-15 - Hiking copy", album_id=album_id)
        source = _make_source(
            tmp_path / "src",
            "2024-07-14 - Hiking",
            album_id=album_id,
        )

        result = invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery), "--reimport"],
        )

        assert result.exit_code == 1
        assert "is shared by several gallery albums" in result.output
        assert "photree albums fix --new-id --album-dir" in result.output


class TestReimportLoss:
    """A reimport that would lose files of the gallery needs ``--force``."""

    @staticmethod
    def _setup(tmp_path: Path) -> tuple[Path, Path, Path]:
        """Return a gallery, its album holding a photo of its own, and the source."""
        gallery = make_gallery(tmp_path, faces_enabled=False)
        album_id = generate_album_id()
        name = "2024-07-14 - Hiking"
        album = _place_gallery_album(gallery, name, album_id=album_id)
        write_file(album / "ios-main/orig-img/IMG_0002.HEIC", "added-in-gallery")
        source = _make_source(tmp_path / "incoming", name, album_id=album_id)
        return gallery, album, source

    @pytest.mark.parametrize("dry_run", [(), ("--dry-run",)])
    @pytest.mark.parametrize("command", ["import", "import-all"])
    def test_loss_is_refused_and_listed(
        self,
        tmp_path: Path,
        command: str,
        dry_run: tuple[str, ...],
    ) -> None:
        gallery, album, source = self._setup(tmp_path)

        result = invoke_cli(
            [
                *("gallery", command, "-a", str(source), "-g", str(gallery)),
                *("--reimport", *dry_run),
            ],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )

        assert result.exit_code == 1
        assert "ios-main/orig-img/IMG_0002.HEIC" in result.output
        assert "--force" in result.output
        assert (album / "ios-main/orig-img/IMG_0002.HEIC").is_file()

    @pytest.mark.parametrize("command", ["import", "import-all"])
    def test_force_lists_the_loss_and_proceeds(
        self,
        tmp_path: Path,
        command: str,
    ) -> None:
        gallery, album, source = self._setup(tmp_path)

        result = invoke_cli(
            [
                *("gallery", command, "-a", str(source), "-g", str(gallery)),
                *("--reimport", "--force"),
            ],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )

        assert result.exit_code == 0, result.output
        assert "ios-main/orig-img/IMG_0002.HEIC" in result.output
        assert not (album / "ios-main/orig-img/IMG_0002.HEIC").exists()

    def test_force_without_reimport_is_a_usage_error(self, tmp_path: Path) -> None:
        gallery, _, source = self._setup(tmp_path)

        result = invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery), "--force"],
        )

        assert result.exit_code == 2


class TestDryRun:
    def test_dry_run_imports_nothing(self, tmp_path: Path) -> None:
        # No face-model stubbing needed: the analyzer factory is injected
        # lazily and dry-run never reaches face detection.
        gallery = make_gallery(tmp_path, faces_enabled=False)
        base = tmp_path / "incoming"
        _make_source(base, "2024-07-14 - Hiking")

        result = invoke_cli(
            ["gallery", "import-all", "-d", str(base), "-g", str(gallery), "--dry-run"],
        )

        assert result.exit_code == 0
        assert "[dry-run] 1 album(s) would be imported, 0 failed." in result.output
        assert not (gallery / "albums" / "2024" / "2024-07-14 - Hiking").exists()


class TestImport:
    def test_imports_and_checks_the_album(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")

        result = invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery)],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )

        assert result.exit_code == 0, result.output
        target = gallery / "albums" / "2024" / "2024-07-14 - Hiking"
        assert (target / "main-img" / "IMG_0001.HEIC").is_file()
        assert "Album ID: " in result.output
        assert "Post-Import Check:" in result.output

    def test_incomplete_derived_data_fails(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")

        result = invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery)],
            runtime=_runtime_refreshing_with(_refresh_with_face_failure),
        )

        assert result.exit_code == 1
        assert "derived data is incomplete" in result.output
        assert "model exploded" in result.output
        assert (gallery / "albums" / "2024" / "2024-07-14 - Hiking").is_dir()

    def test_incomplete_derived_data_still_clusters_faces(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the command exited before clustering the placed album."""
        gallery = make_gallery(tmp_path)
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")

        result = invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery)],
            runtime=_runtime_refreshing_with(_refresh_with_face_failure),
        )

        assert result.exit_code == 1
        assert "face clustering" in result.output

    def test_failed_post_import_check_fails(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")

        result = invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery)],
            runtime=_runtime_refreshing_with(_skipped_refresh),
        )

        assert result.exit_code == 1
        assert "To investigate, run 'photree album check --album-dir" in result.output

    def test_link_mode_override_passes_the_post_import_check(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the check expected the gallery's link mode, not the override."""
        gallery = make_gallery(
            tmp_path,
            link_mode=LinkMode.HARDLINK,
            faces_enabled=False,
        )
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")

        result = invoke_cli(
            [
                "gallery",
                "import",
                "-a",
                str(source),
                "-g",
                str(gallery),
                "--link-mode",
                "copy",
            ],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )

        assert result.exit_code == 0, result.output
        target = gallery / "albums" / "2024" / "2024-07-14 - Hiking"
        main_img = target / "main-img" / "IMG_0001.HEIC"
        assert not main_img.samefile(target / "ios-main" / "orig-img" / "IMG_0001.HEIC")


class TestImportAll:
    def test_imports_and_checks_every_album(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        base = tmp_path / "incoming"
        _make_source(base, "2024-07-14 - Hiking")
        _make_source(base, "2024-07-15 - Beach")

        result = invoke_cli(
            ["gallery", "import-all", "-d", str(base), "-g", str(gallery)],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )

        assert result.exit_code == 0, result.output
        assert "Done. 2 album(s) imported, 0 failed." in result.output

    def test_incomplete_derived_data_still_clusters_faces(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: with no album imported cleanly, clustering was skipped."""
        gallery = make_gallery(tmp_path)
        base = tmp_path / "incoming"
        _make_source(base, "2024-07-14 - Hiking")

        result = invoke_cli(
            ["gallery", "import-all", "-d", str(base), "-g", str(gallery)],
            runtime=_runtime_refreshing_with(_refresh_with_face_failure),
        )

        assert result.exit_code == 1
        assert "face clustering" in result.output
        assert "Post-Import Check:" not in result.output
        assert "0 album(s) imported, 1 failed." in result.output

    def test_failed_post_import_check_fails_the_run(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        base = tmp_path / "incoming"
        _make_source(base, "2024-07-14 - Hiking")

        result = invoke_cli(
            ["gallery", "import-all", "-d", str(base), "-g", str(gallery)],
            runtime=_runtime_refreshing_with(_skipped_refresh),
        )

        assert result.exit_code == 1
        assert "1 failed post-import check" in result.output
        assert "To investigate failures, run:" in result.output

    def test_link_mode_override_passes_the_post_import_check(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the batch check expected the gallery's link mode too."""
        gallery = make_gallery(
            tmp_path,
            link_mode=LinkMode.HARDLINK,
            faces_enabled=False,
        )
        base = tmp_path / "incoming"
        _make_source(base, "2024-07-14 - Hiking")

        result = invoke_cli(
            [
                "gallery",
                "import-all",
                "-d",
                str(base),
                "-g",
                str(gallery),
                "--link-mode",
                "copy",
            ],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )

        assert result.exit_code == 0, result.output
        assert "Done. 1 album(s) imported, 0 failed." in result.output


class TestFaceDetection:
    """Whether the import's refresh detects faces follows ``faces-enabled``."""

    @staticmethod
    def _analyzer_factories_passed(gallery: Path, *args: str) -> list[object]:
        passed: list[object] = []

        def _recording_refresh(
            album_dir: Path,
            *,
            link_mode: LinkMode,
            max_workers: int | None,
            exiftool: ExifTagReader | None,
            analyzer_factory: object,
            **_converter: object,
        ) -> AlbumRefreshResult:
            passed.append(analyzer_factory)
            return _copy_refresh(
                album_dir,
                link_mode=link_mode,
                max_workers=max_workers,
                exiftool=exiftool,
            )

        result = invoke_cli(
            [*args, "-g", str(gallery)],
            runtime=_runtime_refreshing_with(_recording_refresh),
        )
        assert result.exit_code == 0, result.output
        return passed

    def test_import_skips_detection_when_faces_are_disabled(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")

        passed = self._analyzer_factories_passed(
            gallery,
            "gallery",
            "import",
            "-a",
            str(source),
        )

        assert passed == [None]

    def test_import_all_skips_detection_when_faces_are_disabled(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        base = tmp_path / "incoming"
        _make_source(base, "2024-07-14 - Hiking")
        _make_source(base, "2024-07-15 - Beach")

        passed = self._analyzer_factories_passed(
            gallery,
            "gallery",
            "import-all",
            "-d",
            str(base),
        )

        assert passed == [None, None]

    def test_import_detects_when_faces_are_enabled(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=True)
        source = _make_source(tmp_path / "src", "2024-07-14 - Hiking")

        passed = self._analyzer_factories_passed(
            gallery,
            "gallery",
            "import",
            "-a",
            str(source),
        )

        assert len(passed) == 1
        assert passed[0] is not None


class TestStagedRecordings:
    def _import(self, gallery: Path, source: Path, *args: str) -> Result:
        return invoke_cli(
            ["gallery", "import", "-g", str(gallery), "-a", str(source), *args],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )

    def test_files_and_links_them(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-13 - Lake trip - Drive")
        first = _make_source(tmp_path, "2024-07-14 - 01 - Lake trip - Ride")
        second = _make_source(tmp_path, "2024-07-14 - 02 - Lake trip - Hike")
        write_recording(first / GPS_IMPORT_DIR / "ride.gpx")

        planned = self._import(gallery, first, "--dry-run")
        assert "ride.gpx -> " in planned.output
        assert not (gallery / "gps-tracks").exists()
        results = [self._import(gallery, source) for source in (first, second)]

        assert [r.exit_code for r in results] == [0, 0], results[0].output
        [track] = discover_gps_tracks(gallery)
        metadata = load_gps_track_metadata(track)
        assert metadata is not None
        # The second was not there when the recording came: it follows the first.
        for source in (first, second):
            album = gallery / "albums/2024" / source.name
            assert load_yaml_mapping(activities_path(album)) == {
                "recorded": [{"gps-track": format_gps_track_external_id(metadata.id)}],
            }
            assert not (album / GPS_IMPORT_DIR).exists()
        assert (first / GPS_IMPORT_DIR / "ride.gpx").is_file()

    def test_refused_file_stays_and_fails_the_refresh(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        source = _make_source(tmp_path, "2024-07-14 - Lake")
        write_file(source / GPS_IMPORT_DIR / "notes.txt")

        result = self._import(gallery, source)

        assert result.exit_code == 1
        assert "notes.txt: not a FIT" in result.output
        album = gallery / "albums/2024/2024-07-14 - Lake"
        assert (album / GPS_IMPORT_DIR / "notes.txt").is_file()

    def test_warns_when_the_album_is_there_already(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        source = _make_source(
            tmp_path,
            "2024-07-14 - Lake",
            album_id=generate_album_id(),
        )
        self._import(gallery, source)
        recording = write_recording(source / GPS_IMPORT_DIR / "lake.gpx")

        result = self._import(gallery, source)

        assert result.exit_code == 0, result.output
        assert "are not in the gallery" in result.output
        invoke_cli(["gps-tracks", "import", str(recording), "-g", str(gallery)])
        assert "are not in the gallery" not in self._import(gallery, source).output
