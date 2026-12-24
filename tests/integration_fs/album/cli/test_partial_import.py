"""
An album import that stops partway, and what the other commands do about it.

Each test starts from a real import of two std sources whose second one
cannot be read: the first is archived and its staging gone, with no refresh.
"""

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from photree.album.store.partial_import import PartialImportError, find_partial_import
from tests.fakes import invoke_cli
from tests.testkit import make_album, make_gallery, write_file

pytestmark = pytest.mark.skipif(
    os.geteuid() == 0,
    reason="root reads a file whatever its permissions",
)

_ARCHIVED = "std-cam/orig-img/DSC_0001.JPG"
_UNREADABLE = "to-import-std-nelu/orig/DSC_0002.JPG"


def _import(album: Path) -> tuple[int, str]:
    source = album.parents[3] / "ic"
    source.mkdir(exist_ok=True)
    result = invoke_cli(["album", "import", "-a", str(album), "-s", str(source)])
    return result.exit_code, " ".join(result.output.split())


@pytest.fixture
def partly_imported(tmp_path: Path) -> Path:
    # No face detection, which would need a real image and the model.
    gallery = make_gallery(tmp_path, faces_enabled=False)
    album = gallery / "albums/2024/2024-07-14 - Trip"
    write_file(album / "to-import-std-cam/orig/DSC_0001.JPG")
    write_file(album / _UNREADABLE)
    (album / _UNREADABLE).chmod(0)
    exit_code, output = _import(album)
    assert exit_code == 1
    assert "stopped: Permission denied" in output
    assert "'photree album import --album-dir" in output
    return album


class TestPartlyFailedImport:
    def test_leaves_the_first_source_archived_and_the_album_marked(
        self,
        partly_imported: Path,
    ) -> None:
        assert (partly_imported / _ARCHIVED).is_file()
        assert not (partly_imported / "to-import-std-cam").exists()
        assert not (partly_imported / "cam-img").exists()
        assert find_partial_import(partly_imported) == ("std-cam", "std-nelu")

    @pytest.mark.parametrize(
        "args",
        [
            lambda album: ["album", "fix", "--rm-upstream", "--force", "-a", album],
            lambda album: ["album", "fix", "--rm-orphan", "-n", "-a", album],
            lambda album: ["album", "fix-ios", "--rm-orphan-sidecar", "-a", album],
            lambda album: ["album", "rm-media", "-a", album, _ARCHIVED],
            lambda album: [
                "album",
                "fix-exif",
                "--shift-date",
                "1",
                f"{album}/{_ARCHIVED}",
            ],
        ],
        ids=["rm-upstream", "rm-orphan", "fix-ios", "rm-media", "fix-exif"],
    )
    def test_what_would_change_the_media_is_refused(
        self,
        partly_imported: Path,
        args: Callable[[str], list[str]],
    ) -> None:
        result = invoke_cli(args(str(partly_imported)))

        assert isinstance(result.exception, PartialImportError)
        assert (partly_imported / _ARCHIVED).is_file()

    @pytest.mark.parametrize("marked_is_source", [True, False])
    def test_moving_media_out_or_in_is_refused(
        self,
        tmp_path: Path,
        partly_imported: Path,
        *,
        marked_is_source: bool,
    ) -> None:
        other, _ = make_album(tmp_path, "2024-07-15 - Other")
        source, dest, file = (
            (partly_imported, other, _ARCHIVED)
            if marked_is_source
            else (other, partly_imported, "ios-main/orig-img/IMG_0001.HEIC")
        )

        result = invoke_cli(
            ["album", "mv-media", "-s", str(source), "-d", str(dest), file],
        )

        assert isinstance(result.exception, PartialImportError)
        assert (source / file).is_file()

    def test_export_is_refused(self, tmp_path: Path, partly_imported: Path) -> None:
        share = tmp_path / "share"
        write_file(share / ".photree-share")

        for command in ("album", "albums"):
            result = invoke_cli(
                [
                    command,
                    "export",
                    "-a",
                    str(partly_imported),
                    "--share-dir",
                    str(share),
                ],
            )
            assert result.exit_code == 1
        assert "did not finish; run 'photree album import'" in " ".join(
            result.output.split(),
        )
        assert [p.name for p in share.iterdir()] == [".photree-share"]

    def test_gallery_import_is_refused(
        self,
        tmp_path: Path,
        partly_imported: Path,
    ) -> None:
        gallery = make_gallery(tmp_path / "other")

        result = invoke_cli(
            [
                "gallery",
                "import",
                "-a",
                str(partly_imported),
                "--gallery-dir",
                str(gallery),
            ],
        )

        assert result.exit_code == 1
        assert "its last 'album import' did not finish" in result.output
        assert not (gallery / "albums/2024").exists()

    def test_check_reports_it(self, partly_imported: Path) -> None:
        result = invoke_cli(["album", "check", "-a", str(partly_imported)])

        assert result.exit_code == 1
        assert "unfinished import: std-cam, std-nelu" in result.output

    def test_importing_again_finishes_it(self, partly_imported: Path) -> None:
        (partly_imported / _UNREADABLE).chmod(0o644)

        exit_code, output = _import(partly_imported)

        assert exit_code == 0, output
        assert find_partial_import(partly_imported) == ()
        assert (partly_imported / "cam-img/DSC_0001.JPG").is_file()
        assert (partly_imported / "nelu-img/DSC_0002.JPG").is_file()

    def test_refresh_makes_rm_upstream_safe_again(self, partly_imported: Path) -> None:
        refreshed = invoke_cli(["album", "refresh", "-a", str(partly_imported)])
        assert refreshed.exit_code == 0, refreshed.output
        assert find_partial_import(partly_imported) == ()

        fixed = invoke_cli(
            ["album", "fix", "--rm-upstream", "-a", str(partly_imported)],
        )

        assert fixed.exit_code == 0, fixed.output
        assert (partly_imported / _ARCHIVED).is_file()
        assert (partly_imported / _UNREADABLE).exists()
