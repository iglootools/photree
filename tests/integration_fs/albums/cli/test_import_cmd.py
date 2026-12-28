"""
CLI tests for ``albums import`` failure reporting.

A per-album failure used to be counted as a "skip" and its reason discarded,
so a run where every album failed printed a success-shaped summary and exited
0. These cover the reason reaching the user and the exit code reflecting it.
"""

from pathlib import Path

from typer.testing import Result

from photree.album.staging import ios_import_dir
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE
from tests.fakes import invoke_cli
from tests.testkit import make_gallery, write_file

SEL_DIR = ios_import_dir(DEFAULT_MEDIA_SOURCE)


def _image_capture_dir(
    tmp_path: Path,
    names: tuple[str, ...] = ("IMG_0001.HEIC", "IMG_0001.AAE"),
) -> Path:
    ic_dir = tmp_path / "image_capture"
    for name in names:
        write_file(ic_dir / name)
    return ic_dir


def _staged_album(parent: Path, name: str, selected: str = "IMG_0001.HEIC") -> Path:
    album = parent / name
    write_file(album / SEL_DIR / selected)
    return album


def _invoke(albums_dir: Path, ic_dir: Path) -> Result:
    return invoke_cli(
        [
            "albums",
            "import",
            "-d",
            str(albums_dir),
            "-s",
            str(ic_dir),
            "--skip-heic-to-jpeg",
        ],
    )


class TestFailureReporting:
    def test_failure_reason_is_printed_and_exit_code_is_nonzero(
        self,
        tmp_path: Path,
    ) -> None:
        ic_dir = _image_capture_dir(tmp_path)
        albums_dir = tmp_path / "albums"
        album = _staged_album(albums_dir, "2024-07-14 - Hiking")
        # A regular file where the archive directory must be created makes the
        # import of this one album fail without aborting the batch.
        write_file(album / "ios-main")

        result = _invoke(albums_dir, ic_dir)

        assert result.exit_code == 1
        assert "1 failed" in result.output
        assert "Failed albums:" in result.output
        assert "2024-07-14 - Hiking" in result.output
        assert "Not a directory" in result.output
        assert "photree album import --album-dir" in result.output

    def test_failures_are_not_counted_as_skips(self, tmp_path: Path) -> None:
        ic_dir = _image_capture_dir(tmp_path)
        albums_dir = tmp_path / "albums"
        write_file(_staged_album(albums_dir, "2024-07-14 - Hiking") / "ios-main")
        # An album with no staging entry at all: that one is a genuine skip.
        (albums_dir / "2024-07-15 - Rest").mkdir()

        result = _invoke(albums_dir, ic_dir)

        assert "0 album(s) imported, 1 failed, 1 skipped." in result.output

    def test_all_succeeding_exits_zero(self, tmp_path: Path) -> None:
        # A fake HEIC would fail face detection (and, rightly, the album): a
        # standalone video gives face detection nothing to do.
        ic_dir = _image_capture_dir(tmp_path, ("IMG_0001.MOV",))
        albums_dir = tmp_path / "albums"
        album = _staged_album(albums_dir, "2024-07-14 - Hiking", "IMG_0001.MOV")

        result = _invoke(albums_dir, ic_dir)

        assert result.exit_code == 0
        assert "0 failed" in result.output
        assert (album / "ios-main" / "orig-vid" / "IMG_0001.MOV").exists()


class TestFacesDisabledGallery:
    def test_import_skips_face_detection(self, tmp_path: Path) -> None:
        """The fake HEIC would fail face detection, were it run."""
        ic_dir = _image_capture_dir(tmp_path)
        gallery = make_gallery(tmp_path, faces_enabled=False)
        albums_dir = gallery / "albums" / "2024"
        _staged_album(albums_dir, "2024-07-14 - Hiking")

        result = _invoke(albums_dir, ic_dir)

        assert result.exit_code == 0, result.output
        assert "face detection failed" not in result.output


class TestUnreadableSelectionCsv:
    def test_non_utf8_csv_refuses_the_batch_and_names_the_file(
        self,
        tmp_path: Path,
    ) -> None:
        ic_dir = _image_capture_dir(tmp_path)
        albums_dir = tmp_path / "albums"
        album = _staged_album(albums_dir, "2024-07-14 - Hiking")
        (album / "to-import-ios-other.csv").write_bytes(
            "IMG_0001.HEIC,Café\n".encode("latin-1"),
        )

        result = _invoke(albums_dir, ic_dir)

        assert result.exit_code == 1
        assert "Validation failed for 2024-07-14 - Hiking:" in result.output
        assert (
            "[ios:other] to-import-ios-other.csv: not UTF-8 text (save it as CSV UTF-8)"
        ) in result.output
        assert not (album / "ios-main").exists()
