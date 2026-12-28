from pathlib import Path

import pytest

from photree.album.id import generate_album_id
from photree.album.store.metadata import save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.foundation.layout import BROWSABLE_DIR, PHOTREE_DIR
from tests.fakes import invoke_cli
from tests.testkit import make_gallery, make_gallery_collection, write_file


def _setup_album(gallery: Path, name: str = "2024-07-14 - Trip") -> Path:
    """Create an album with an empty std source, which refresh converts nothing in."""
    album_dir = gallery / "albums" / name[:4] / name
    (album_dir / "std-cam" / "orig-img").mkdir(parents=True)
    (album_dir / "cam-jpg").mkdir()
    save_album_metadata(album_dir, AlbumMetadata(id=generate_album_id()))
    return album_dir


def _refresh(gallery: Path, *args: str) -> tuple[int, str]:
    result = invoke_cli(["gallery", "refresh", "-g", str(gallery), *args])
    return result.exit_code, result.output


class TestGalleryRefreshWithoutAlbums:
    def test_collections_and_browsable_are_refreshed(self, tmp_path: Path) -> None:
        """Regression: "no albums" exited 0 before the gallery-level stages ran."""
        gallery = make_gallery(tmp_path, faces_enabled=False)
        make_gallery_collection(gallery, "2024-07 - Summer")

        exit_code, output = _refresh(gallery)

        assert exit_code == 0
        assert "No albums found." in output
        assert "Collections:" in output
        assert "✓ browsable (0 album(s), 1 collection(s), 0 symlink(s))" in output


class TestGalleryRefreshStages:
    def test_clean_gallery_renders_browsable(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _setup_album(gallery)

        exit_code, output = _refresh(gallery)

        assert exit_code == 0
        assert "Done. 1 album(s) refreshed, 0 failed." in output
        assert "✓ browsable (1 album(s), 0 collection(s), 1 symlink(s))" in output
        assert (
            gallery
            / BROWSABLE_DIR
            / "public"
            / "albums"
            / "by-year"
            / "2024"
            / "2024-07-14 - Trip"
            / "cam-jpg"
        ).is_symlink()

    def test_dry_run_renders_nothing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _setup_album(gallery)

        exit_code, output = _refresh(gallery, "--dry-run")

        assert exit_code == 0
        assert "[dry-run] 1 album(s) would be refreshed, 0 failed." in output
        assert not (gallery / BROWSABLE_DIR).exists()

    def test_dry_run_fails_on_a_browsable_render_error(self, tmp_path: Path) -> None:
        """Regression: a dry run reported success where the real run exited 1."""
        gallery = make_gallery(tmp_path, faces_enabled=False)
        col_a, cid_a = make_gallery_collection(gallery, "2024 - A")
        _, cid_b = make_gallery_collection(gallery, "2024 - B", collections=[cid_a])
        meta_a = load_collection_metadata(col_a)
        assert meta_a is not None
        save_collection_metadata(
            col_a,
            meta_a.model_copy(update={"collections": [cid_b]}),
        )

        exit_code, output = _refresh(gallery, "--dry-run")

        assert exit_code == 1
        assert "cycle detected: collection" in output
        assert "✓ browsable" not in output

    def test_collection_error_fails_before_browsable(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _setup_album(gallery)
        broken = gallery / "collections" / "Broken"
        (broken / PHOTREE_DIR).mkdir(parents=True)
        (broken / PHOTREE_DIR / "collection.yaml").write_text("", encoding="utf-8")

        exit_code, output = _refresh(gallery)

        assert exit_code == 1
        assert "collection metadata cannot be read" in output
        assert "Browsable:" not in output
        assert not (gallery / BROWSABLE_DIR).exists()

    def test_browsable_error_fails_the_refresh(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _setup_album(gallery)
        stray = gallery / BROWSABLE_DIR / "notes.txt"
        stray.parent.mkdir()
        stray.write_text("keep me", encoding="utf-8")

        exit_code, output = _refresh(gallery)

        assert exit_code == 1
        assert "browsable/ contains a regular file" in output
        assert stray.read_text(encoding="utf-8") == "keep me"

    @pytest.mark.parametrize("args", [(), ("--dry-run",)])
    def test_member_id_that_is_not_a_uuid_is_reported_and_skipped(
        self,
        tmp_path: Path,
        args: tuple[str, ...],
    ) -> None:
        """Regression: a typo in collection.yaml ended the refresh with a traceback."""
        gallery = make_gallery(tmp_path, faces_enabled=False)
        make_gallery_collection(gallery, "2024-07 - Summer", albums=["not-a-uuid"])

        exit_code, output = _refresh(gallery, *args)

        assert exit_code == 0, output
        assert "2024-07 - Summer: album not-a-uuid" in output
        assert "photree collection check --dir" in output


def _setup_album_with_images(gallery: Path) -> Path:
    """
    Create an album whose image face detection would fail on its fake media.

    The failure makes it visible whether a command ran face detection.
    """
    album_dir = _setup_album(gallery)
    original = album_dir / "ios-main" / "orig-img" / "IMG_0410.HEIC"
    write_file(original)
    # In sync with the gallery's hardlink mode, so refresh converts nothing.
    (album_dir / "main-img").mkdir()
    (album_dir / "main-img" / "IMG_0410.HEIC").hardlink_to(original)
    write_file(album_dir / "main-jpg" / "IMG_0410.jpg")
    return album_dir


class TestGalleryRefreshFaces:
    def test_faces_disabled_skips_face_detection(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        album_dir = _setup_album_with_images(gallery)

        exit_code, output = _refresh(gallery)

        assert exit_code == 0, output
        assert "face detection failed" not in output
        assert not (album_dir / PHOTREE_DIR / "faces").exists()
        assert "Face clustering:" not in output

    def test_faces_enabled_runs_face_detection(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=True)
        _setup_album_with_images(gallery)

        exit_code, output = _refresh(gallery)

        assert exit_code == 1
        assert "face detection failed" in output


class TestClusterFacesRedetect:
    def test_redetect_runs_face_detection_when_faces_are_disabled(
        self,
        tmp_path: Path,
    ) -> None:
        """Asked for by name, detection runs whatever ``faces-enabled`` says."""
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _setup_album_with_images(gallery)

        result = invoke_cli(
            ["gallery", "cluster-faces", "-g", str(gallery), "--redetect"],
        )

        assert result.exit_code == 1
        assert "face detection failed" in result.output


class TestRefreshThumbsReclusters:
    """Regenerating every thumbnail re-detects every image: re-cluster fully."""

    def test_gallery_refresh_with_refresh_face_thumbs(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)

        exit_code, output = _refresh(gallery, "--refresh-face-thumbs")

        assert exit_code == 0, output
        assert "✓ face clustering (0 face(s), 0 cluster(s), full)" in output

    def test_cluster_faces_with_refresh_thumbs(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)

        result = invoke_cli(
            ["gallery", "cluster-faces", "-g", str(gallery), "--refresh-thumbs"],
        )

        assert result.exit_code == 0, result.output
        assert "✓ face clustering (0 face(s), 0 cluster(s), full)" in result.output
