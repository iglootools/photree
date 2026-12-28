import errno
from pathlib import Path

import numpy as np
import pytest

from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE
from photree.common.replacement import ExchangeFn, exchange_paths
from photree.foundation.ids import AlbumId
from photree.foundation.staging import StagingKind, staging_dir
from photree.gallery.faces.clustering import build_faiss_index, load_faiss_index
from photree.gallery.faces.manifest import (
    GalleryFaceState,
    faiss_index_path,
    gallery_faces_dir,
    load_checksums,
    load_clusters,
    load_manifest,
    save_face_state,
)
from photree.gallery.faces.protocol import (
    AlbumFaceChecksums,
    FaceClusteringResult,
    FaceManifest,
    FaceReference,
)
from tests.testkit import write_file


def _state(face_count: int) -> GalleryFaceState:
    embeddings = np.eye(face_count, 512, dtype=np.float32)
    return GalleryFaceState(
        index=build_faiss_index(embeddings),
        manifest=FaceManifest(
            faces=[
                FaceReference(
                    album_id="album",
                    media_source=DEFAULT_MEDIA_SOURCE,
                    media_key=f"{i:04d}",
                    face_index=0,
                )
                for i in range(face_count)
            ],
        ),
        clusters=FaceClusteringResult(threshold=0.45, face_count=face_count),
        checksums=AlbumFaceChecksums(
            albums={AlbumId("album"): {DEFAULT_MEDIA_SOURCE: "checksum"}},
        ),
    )


class TestSaveFaceState:
    def test_save_leaves_only_the_four_files(self, tmp_path: Path) -> None:
        save_face_state(tmp_path, _state(2))

        assert sorted(p.name for p in gallery_faces_dir(tmp_path).iterdir()) == [
            "album-checksums.yaml",
            "clusters.yaml",
            "face-index.faiss",
            "face-manifest.yaml",
        ]

    def test_save_failing_while_writing_keeps_the_previous_files(
        self,
        tmp_path: Path,
    ) -> None:
        save_face_state(tmp_path, _state(1))

        def fail(_new: Path, _live: Path) -> bool:
            raise OSError(errno.EIO, "exchange failed")

        with pytest.raises(OSError, match="exchange failed"):
            save_face_state(tmp_path, _state(2), exchange=fail)

        index = load_faiss_index(faiss_index_path(tmp_path))
        manifest = load_manifest(tmp_path)
        assert index is not None
        assert manifest is not None
        assert (index.ntotal, len(manifest.faces)) == (1, 1)
        assert not staging_dir(tmp_path, StagingKind.FACES).exists()

    @pytest.mark.parametrize(
        "exchange",
        [
            pytest.param(exchange_paths, id="exchanged"),
            pytest.param(lambda _new, _live: False, id="renamed-one-by-one"),
        ],
    )
    def test_second_save_replaces_all_four_files(
        self,
        tmp_path: Path,
        exchange: ExchangeFn,
    ) -> None:
        save_face_state(tmp_path, _state(1))
        save_face_state(tmp_path, _state(2), exchange=exchange)

        index = load_faiss_index(faiss_index_path(tmp_path))
        manifest = load_manifest(tmp_path)
        clusters = load_clusters(tmp_path)
        assert index is not None
        assert manifest is not None
        assert clusters is not None
        assert (index.ntotal, len(manifest.faces), clusters.face_count) == (2, 2, 2)
        assert load_checksums(tmp_path) == _state(2).checksums
        assert not staging_dir(tmp_path, StagingKind.FACES).exists()

    def test_leftover_of_a_killed_save_is_not_kept(self, tmp_path: Path) -> None:
        write_file(staging_dir(tmp_path, StagingKind.FACES) / "leftover")

        save_face_state(tmp_path, _state(1))

        assert not (gallery_faces_dir(tmp_path) / "leftover").exists()
