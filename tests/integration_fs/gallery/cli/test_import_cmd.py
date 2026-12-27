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
from photree.album.store.metadata import load_album_metadata, save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.collection.event_joining import read_events
from photree.collection.id import format_collection_external_id
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import ThemeCategory, ThemeMatches
from photree.common.exif import ExifTagReader
from photree.common.sysdeps import SystemDependency
from photree.foundation.linking import LinkMode
from photree.foundation.metadata_io import load_yaml_mapping
from photree.gps_track.id import format_gps_track_external_id
from photree.gps_track.store.discovery import discover_gps_tracks
from photree.gps_track.store.metadata import load_gps_track_metadata
from tests.fakes import copy_convert_single, fake_album_runtime, invoke_cli
from tests.testkit import (
    make_event,
    make_gallery,
    make_gallery_album,
    make_theme,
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


class TestSeries:
    """The series of a new album puts it in an event."""

    @staticmethod
    def _import(gallery: Path, base: Path, *args: str) -> str:
        result = invoke_cli(
            ["gallery", "import-all", "-d", str(base), "-g", str(gallery), *args],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )
        assert result.exit_code == 0, result.output
        return result.output

    @staticmethod
    def _events(gallery: Path) -> dict[str, set[str]]:
        """Return the names of the albums each event lists, but for automatic ones."""
        names = {
            metadata.id: album.name
            for album in gallery.glob("albums/*/*")
            if (metadata := load_album_metadata(album)) is not None
        }
        return {
            event.path.name: {names[album_id] for album_id in event.albums}
            for event in read_events(gallery)
            if (made := load_collection_metadata(event.path)) is not None
            and not made.is_automatic
        }

    def test_import_creates_the_event_and_a_later_one_joins_it(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        town = "2024-07-14 - Trip to Lisbon - Old town"
        beach = "2024-07-15 - Trip to Lisbon - Beach [private]"
        hills = "2024-07-18 - Trip to Lisbon - Hills"
        for name in (town, beach, "2024-07-20 - Picnic"):
            _make_source(tmp_path / "first", name)
        _make_source(tmp_path / "second", hills)

        output = self._import(gallery, tmp_path / "first")

        assert "2024-07-14--2024-07-15 - Trip to Lisbon (new)" in output
        assert self._events(gallery) == {
            "2024-07-14--2024-07-15 - Trip to Lisbon": {town, beach},
        }

        self._import(gallery, tmp_path / "second")

        assert self._events(gallery) == {
            "2024-07-14--2024-07-18 - Trip to Lisbon": {town, beach, hills},
        }

    def test_reimport_leaves_an_album_out_of_the_event(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        name = "2024-07-14 - Trip to Lisbon - Old town"
        album_id = generate_album_id()
        _place_gallery_album(gallery, name, album_id=album_id)
        make_gallery_album(gallery, "2024-07-15 - Trip to Lisbon - Hills")
        _make_source(tmp_path / "incoming", name, album_id=album_id)

        self._import(gallery, tmp_path / "incoming", "--reimport")

        assert self._events(gallery) == {}

    def test_album_an_event_still_lists_stays_there(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        name = "2024-07-14 - Trip to Lisbon - Old town"
        album_id = generate_album_id()
        make_event(gallery, "2024-07-14 - Weekend", albums=[album_id])
        make_gallery_album(gallery, "2024-07-15 - Trip to Lisbon - Hills")
        _make_source(tmp_path / "incoming", name, album_id=album_id)

        self._import(gallery, tmp_path / "incoming")

        assert self._events(gallery) == {"2024-07-14 - Weekend": {name}}

    def test_event_given_replaces_the_one_of_the_series(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        drive = "2024-07-14 - Road trip - Drive"
        ice = "2024-07-16 - Ice cave"
        lava = "2024-07-18 - Lava field"
        make_event(gallery, "2024-07-01 - Iceland")
        make_gallery_album(gallery, "2024-07-13 - Road trip - Packing")
        _make_source(tmp_path / "first", drive)
        _make_source(tmp_path / "second", ice)
        _make_source(tmp_path / "third", lava)

        self._import(gallery, tmp_path / "first", "--event", "Iceland")
        self._import(gallery, tmp_path / "second", "--event", "Iceland/Glacier days")
        self._import(gallery, tmp_path / "third", "--event", "Iceland/Glacier days")

        glacier = "2024-07-16--2024-07-18 - Glacier days"
        assert self._events(gallery) == {
            "2024-07-01 - Iceland": set(),
            "2024-07-14--2024-07-18 - Iceland": {drive},
            glacier: {ice, lava},
        }
        [iceland] = [e for e in read_events(gallery) if e.collections]
        assert iceland.path.name == "2024-07-14--2024-07-18 - Iceland"

    def test_event_given_by_id_is_joined_whatever_its_dates(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        old, new = "2024-07-14 - Drive", "2024-09-01 - Ice cave"
        _, drive = make_gallery_album(gallery, old)
        _, iceland = make_event(gallery, "2024-07-14 - Iceland", albums=[drive])
        _make_source(tmp_path / "incoming", new)

        self._import(
            gallery,
            tmp_path / "incoming",
            *("--event", f"{format_collection_external_id(iceland)}/Glacier days"),
        )

        assert self._events(gallery) == {
            "2024-07-14--2024-09-01 - Iceland": {old},
            "2024-09-01 - Glacier days": {new},
        }
        [outer] = [e for e in read_events(gallery) if e.collections]
        assert outer.id == iceland

    def test_dry_run_names_every_new_event(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _make_source(tmp_path / "incoming", "2024-07-14 - Ice cave")

        output = self._import(
            gallery,
            tmp_path / "incoming",
            *("--event", "Iceland / Glacier days", "--dry-run"),
        )

        assert "2024-07-14 - Iceland (new) / 2024-07-14 - Glacier days (new)" in output
        assert self._events(gallery) == {}

    def test_dry_run_lists_the_event_and_creates_nothing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        for name in ("2024-07-14 - 01 - Trip - Town", "2024-07-14 - 02 - Trip - Hills"):
            _make_source(tmp_path / "incoming", name)

        output = self._import(gallery, tmp_path / "incoming", "--dry-run")

        assert "2024-07-14 - Trip (new)" in output
        assert self._events(gallery) == {}


class TestAssignment:
    """``--event``, ``--theme`` and ``--activity``, on both import commands."""

    @staticmethod
    def _import(gallery: Path, source: Path, *args: str) -> Result:
        return invoke_cli(
            ["gallery", "import", "-a", str(source), "-g", str(gallery), *args],
            runtime=_runtime_refreshing_with(_copy_refresh),
        )

    def test_adds_the_album_to_themes_and_gives_it_activities(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        by_hand = make_theme(gallery, "Family")
        by_activity = make_theme(gallery, "Hiking", activities=["hiking"])
        album_id = generate_album_id()
        source = _make_source(tmp_path, "2024-07-14 - Ridge", album_id=album_id)

        result = self._import(
            gallery,
            source,
            *("--theme", "Family", "--activity", "hiking"),
        )

        assert result.exit_code == 0, result.output
        activities = activities_path(gallery / "albums/2024/2024-07-14 - Ridge")
        assert load_yaml_mapping(activities) == {"activities": [{"type": "hiking"}]}
        family = load_collection_metadata(by_hand)
        hiking = load_collection_metadata(by_activity)
        assert family is not None
        assert family.albums == [album_id]
        assert hiking is not None
        assert hiking.matched is not None
        assert hiking.matched.albums == [album_id]
        assert "check its spelling" not in result.output

    def test_gives_an_activity_to_the_outermost_event(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        trips = make_theme(gallery, "Trips", activities=["trip"])
        source = _make_source(tmp_path, "2024-07-14 - Ridge")

        result = self._import(
            gallery,
            source,
            *("--event", "Iceland/Glacier days", "--event-activity", "trip"),
        )

        assert result.exit_code == 0, result.output
        assert "Activities of the event: trip" in result.output
        assert "check its spelling" not in result.output
        events = {
            path.name: metadata
            for path in discover_collections(gallery / "collections/events")
            if (metadata := load_collection_metadata(path)) is not None
        }
        outer = events["2024-07-14 - Iceland"]
        assert outer.activities == ["trip"]
        assert events["2024-07-14 - Glacier days"].activities is None
        theme = load_collection_metadata(trips)
        assert theme is not None
        assert theme.matched == ThemeMatches(collections=[outer.id])

    def test_theme_name_in_two_categories_is_a_usage_error(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        for category in (ThemeCategory.PEOPLE, ThemeCategory.CELEBRATIONS):
            make_theme(gallery, "Family", category=category)
        source = _make_source(tmp_path, "2024-07-14 - Ridge")

        result = self._import(gallery, source, "--theme", "Family")

        assert result.exit_code == 2
        assert "Several themes are named 'Family'" in result.output

    def test_theme_with_a_filter_is_refused_and_says_what_to_add(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        make_theme(gallery, "Hiking", activities=["hiking", "backpacking"])
        source = _make_source(tmp_path, "2024-07-14 - Ridge")

        result = self._import(gallery, source, "--theme", "Hiking")

        assert result.exit_code == 2
        assert "the activity hiking or backpacking" in result.output
        assert "--activity" in result.output
        assert not (gallery / "albums/2024/2024-07-14 - Ridge").exists()

    def test_theme_is_given_by_id(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        theme_dir = make_theme(gallery, "Family")
        theme = load_collection_metadata(theme_dir)
        assert theme is not None
        album_id = generate_album_id()
        source = _make_source(tmp_path, "2024-07-14 - Ridge", album_id=album_id)
        external_id = format_collection_external_id(theme.id)

        result = self._import(gallery, source, "--theme", external_id)

        assert result.exit_code == 0, result.output
        family = load_collection_metadata(theme_dir)
        assert family is not None
        assert family.albums == [album_id]

    def test_id_of_another_kind_is_a_usage_error(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        theme = load_collection_metadata(make_theme(gallery, "Family"))
        assert theme is not None
        source = _make_source(tmp_path, "2024-07-14 - Ridge")
        external_id = format_collection_external_id(theme.id)

        result = self._import(gallery, source, "--event", external_id)

        assert result.exit_code == 2
        assert "No event has the ID" in result.output
        assert read_events(gallery) == ()

    def test_unknown_activity_gets_a_warning(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        source = _make_source(tmp_path, "2024-07-14 - Ridge")

        result = self._import(gallery, source, "--activity", "hikking")

        assert result.exit_code == 0, result.output
        assert "activity 'hikking': check its spelling" in result.output

    def test_lists_the_themes_the_album_may_belong_to(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        make_theme(gallery, "Lakes", suggestion_words=["lake"])
        make_gallery_album(gallery, "2024-07-01 - Blue lake")
        source = _make_source(tmp_path, "2024-07-14 - Green lake")

        result = self._import(gallery, source)

        assert result.exit_code == 0, result.output
        _, _, suggested = result.output.partition("may belong to:")
        assert "Lakes" in suggested
        assert "2024-07-14 - Green lake" in suggested
        assert "Blue lake" not in suggested

    @pytest.mark.parametrize(
        ("args", "said"),
        [
            (("--theme", "Familly"), "No theme is named 'Familly'"),
            (("--theme", "collection_unknown"), "No theme has the ID"),
            (("--event", "Iceland//Days"), "title or ID of an event"),
            (("--event", "Iceland/iceland"), "title or ID of an event"),
            (("--event", "Iceland/collection_unknown"), "No event has the ID"),
            (("--activity", " "), "--activity cannot be empty"),
            (
                ("--event-activity", "trip"),
                "--event-activity only applies with --event",
            ),
        ],
    )
    def test_wrong_value_is_a_usage_error(
        self,
        tmp_path: Path,
        args: tuple[str, str],
        said: str,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        source = _make_source(tmp_path, "2024-07-14 - Ridge")

        result = self._import(gallery, source, *args)

        assert result.exit_code == 2
        assert said in result.output
        assert not (gallery / "albums/2024").exists()

    def test_album_already_in_an_event_is_refused(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        album_id = generate_album_id()
        make_event(gallery, "2024-07-14 - Weekend", albums=[album_id])
        source = _make_source(tmp_path, "2024-07-14 - Ridge", album_id=album_id)

        result = self._import(gallery, source, "--event", "Iceland")

        assert result.exit_code == 1
        assert "already in the event" in result.output

    def test_event_nested_elsewhere_is_refused(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _, days = make_event(gallery, "2024-07-14 - Glacier days")
        make_event(gallery, "2024-07-14 - Greenland", collections=[days])
        source = _make_source(tmp_path, "2024-07-14 - Ridge")

        result = self._import(gallery, source, "--event", "Iceland/Glacier days")

        assert result.exit_code == 1
        assert "already nested in" in result.output
        assert "Greenland" in result.output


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
