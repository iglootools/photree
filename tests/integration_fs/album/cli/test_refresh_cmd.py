from pathlib import Path

from photree.album.id import generate_album_id
from photree.album.store.media_metadata import load_media_metadata
from photree.album.store.metadata import save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.foundation.linking import LinkMode
from tests.fakes import invoke_cli
from tests.testkit import make_gallery, write_file


def _setup_album(album_dir: Path, *, images: bool = True) -> None:
    """
    Create a minimal album with archive, browsable, and JPEG dirs in sync.

    With images, face detection has work to do — and fails on the fake media,
    which the refresh now reports. Tests about other steps use videos only.
    """
    album_dir.mkdir(parents=True, exist_ok=True)
    save_album_metadata(album_dir, AlbumMetadata(id=generate_album_id()))
    write_file(album_dir / "ios-main" / "orig-vid" / "IMG_0115.MOV")
    write_file(album_dir / "main-vid" / "IMG_0115.MOV")
    if images:
        write_file(album_dir / "ios-main" / "orig-img" / "IMG_0410.HEIC")
        write_file(album_dir / "ios-main" / "orig-img" / "IMG_0411.HEIC")
        write_file(album_dir / "main-img" / "IMG_0410.HEIC")
        write_file(album_dir / "main-img" / "IMG_0411.HEIC")
        write_file(album_dir / "main-jpg" / "IMG_0410.jpg")
        write_file(album_dir / "main-jpg" / "IMG_0411.jpg")


def _snapshot(album: Path) -> dict[str, tuple[bytes, int]]:
    """Return every file under *album* with its content and mtime."""
    return {
        str(f.relative_to(album)): (f.read_bytes(), f.stat().st_mtime_ns)
        for f in album.rglob("*")
        if f.is_file()
    }


class TestAlbumRefresh:
    def test_creates_media_ids(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_album(album, images=False)

        result = invoke_cli(["album", "refresh", "-a", str(album)])

        assert result.exit_code == 0
        assert load_media_metadata(album) is not None

    def test_dry_run(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_album(album)

        result = invoke_cli(["album", "refresh", "-a", str(album), "--dry-run"])

        assert result.exit_code == 0
        assert load_media_metadata(album) is None

    def test_dry_run_labels_summary_line(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_album(album, images=False)

        result = invoke_cli(["album", "refresh", "-a", str(album), "-n"])

        assert result.exit_code == 0
        assert "[dry-run] ✓ album refresh planned" in result.output

    def test_second_run_changes_nothing(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_album(album, images=False)
        invoke_cli(["album", "refresh", "-a", str(album)])
        after_first = _snapshot(album)

        result = invoke_cli(["album", "refresh", "-a", str(album)])

        assert result.exit_code == 0
        assert _snapshot(album) == after_first

    def test_face_detection_failures_are_reported(self, tmp_path: Path) -> None:
        """Regression: face failures used to be dropped and the refresh exit 0."""
        album = tmp_path / "album"
        _setup_album(album)

        result = invoke_cli(["album", "refresh", "-a", str(album)])

        assert result.exit_code == 1
        assert "face detection failed for 2 image(s)" in result.output
        assert "main/0410 (thumbnail)" in result.output
        assert "photree album detect-faces --album-dir" in result.output
        # The other steps still ran
        assert load_media_metadata(album) is not None


class TestRefreshInAGalleryWithFacesDisabled:
    """``faces-enabled: false`` keeps face detection out of every refresh."""

    def test_album_refresh_skips_face_detection(self, tmp_path: Path) -> None:
        # Copy mode keeps the album's separate browsable files in sync.
        gallery = make_gallery(tmp_path, link_mode=LinkMode.COPY, faces_enabled=False)
        album = gallery / "albums" / "2024" / "2024-07-14 - Trip"
        _setup_album(album)

        result = invoke_cli(["album", "refresh", "-a", str(album)])

        assert result.exit_code == 0, result.output
        assert "face detection failed" not in result.output

    def test_albums_refresh_skips_face_detection(self, tmp_path: Path) -> None:
        # Copy mode keeps the album's separate browsable files in sync.
        gallery = make_gallery(tmp_path, link_mode=LinkMode.COPY, faces_enabled=False)
        album = gallery / "albums" / "2024" / "2024-07-14 - Trip"
        _setup_album(album)

        result = invoke_cli(["albums", "refresh", "-a", str(album)])

        assert result.exit_code == 0, result.output
        assert "face detection failed" not in result.output


class TestAlbumRefreshOfANonAlbum:
    def test_directory_without_album_or_media_source_is_refused(
        self,
        tmp_path: Path,
    ) -> None:
        not_album = tmp_path / "gallery root"
        write_file(not_album / "notes.txt")

        result = invoke_cli(["album", "refresh", "-a", str(not_album)])

        assert result.exit_code == 1
        assert "Not an album" in result.output
        assert "photree album init --album-dir" in result.output
        assert sorted(p.name for p in not_album.iterdir()) == ["notes.txt"]

    def test_media_source_without_album_yaml_is_refreshed(
        self,
        tmp_path: Path,
    ) -> None:
        album = tmp_path / "album"
        write_file(album / "ios-main" / "orig-vid" / "IMG_0115.MOV")

        result = invoke_cli(["album", "refresh", "-a", str(album)])

        assert result.exit_code == 0, result.output
        assert load_media_metadata(album) is not None
