"""
Gallery face manifest I/O — load/save manifest, clusters, and checksums.

A file that exists but cannot be read raises
:class:`~photree.foundation.metadata_io.InvalidMetadataError` rather than reading as
absent: a corrupt ``clusters.yaml`` treated as missing would trigger a silent
full re-cluster that mints fresh cluster UUIDs and loses every identity.
"""

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel

from photree.common.filechanges import rename_path, replacing
from photree.common.replacement import ExchangeFn, exchange_paths
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    load_yaml_mapping,
    validate_metadata,
    write_yaml,
)
from photree.foundation.staging import StagingKind, prune_staging_dir, staging_dir
from photree.gallery.faces.protocol import (
    FACE_CHECKSUMS_FILE,
    FACE_CLUSTERS_FILE,
    FACE_INDEX_FILE,
    FACE_MANIFEST_FILE,
    FACES_DIR,
    AlbumFaceChecksums,
    FaceClusteringResult,
    FaceManifest,
)

if TYPE_CHECKING:
    # Annotations only: faiss is imported in the functions that use it, to keep
    # the face ML stack out of CLI startup.
    import faiss

# The checksums say which faces the other files hold, so they come last.
_RENAME_ORDER = (
    FACE_INDEX_FILE,
    FACE_MANIFEST_FILE,
    FACE_CLUSTERS_FILE,
    FACE_CHECKSUMS_FILE,
)


def gallery_faces_dir(gallery_dir: Path) -> Path:
    """Return ``<gallery>/.photree/faces/``."""
    return gallery_dir / PHOTREE_DIR / FACES_DIR


def manifest_path(gallery_dir: Path) -> Path:
    """Return the path of the gallery's face manifest file."""
    return gallery_faces_dir(gallery_dir) / FACE_MANIFEST_FILE


def clusters_path(gallery_dir: Path) -> Path:
    """Return the path of the gallery's face clusters file."""
    return gallery_faces_dir(gallery_dir) / FACE_CLUSTERS_FILE


def checksums_path(gallery_dir: Path) -> Path:
    """Return the path of the gallery's per-album face checksums file."""
    return gallery_faces_dir(gallery_dir) / FACE_CHECKSUMS_FILE


def faiss_index_path(gallery_dir: Path) -> Path:
    """Return the path of the gallery's FAISS face index file."""
    return gallery_faces_dir(gallery_dir) / FACE_INDEX_FILE


def _load_yaml[M: BaseModel](path: Path, model_cls: type[M]) -> M | None:
    """Load *path* as *model_cls*, or ``None`` when the file does not exist."""
    raw = load_yaml_mapping(path)
    return validate_metadata(path, model_cls, raw) if raw is not None else None


def _save_yaml(path: Path, model: BaseModel) -> None:
    """Save a Pydantic model to YAML (kebab-case aliases)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    write_yaml(path, model.model_dump(by_alias=True, mode="json"))


def load_manifest(gallery_dir: Path) -> FaceManifest | None:
    """
    Read the gallery's face manifest, or ``None`` if it does not exist.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when it is
    corrupt.
    """
    return _load_yaml(manifest_path(gallery_dir), FaceManifest)


def load_clusters(gallery_dir: Path) -> FaceClusteringResult | None:
    """
    Read the gallery's face clusters, or ``None`` if they do not exist.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when the
    file is corrupt.
    """
    return _load_yaml(clusters_path(gallery_dir), FaceClusteringResult)


def load_checksums(gallery_dir: Path) -> AlbumFaceChecksums | None:
    """
    Read the gallery's per-album face checksums, or ``None`` if they do not exist.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when the
    file is corrupt.
    """
    return _load_yaml(checksums_path(gallery_dir), AlbumFaceChecksums)


def save_checksums(gallery_dir: Path, checksums: AlbumFaceChecksums) -> None:
    """Write *checksums* as the gallery's per-album face checksums, making its dir."""
    _save_yaml(checksums_path(gallery_dir), checksums)


@dataclass(frozen=True)
class GalleryFaceState:
    """Everything a clustering refresh saves, which only makes sense together."""

    index: faiss.IndexFlatIP
    manifest: FaceManifest
    clusters: FaceClusteringResult
    checksums: AlbumFaceChecksums


def save_face_state(
    gallery_dir: Path,
    state: GalleryFaceState,
    *,
    exchange: ExchangeFn = exchange_paths,
) -> None:
    """
    Save *state*'s four files in one step, so a reader finds all of one save.

    They are written to a directory in the gallery's staging area, which then
    changes places with the current one: an interrupted save leaves the previous
    state whole, cluster IDs included.

    Where the filesystem cannot exchange two directories, the files are renamed
    into place one by one, checksums last. Moving the current directory aside
    instead would leave none, and lose the cluster IDs, if interrupted there. An
    interruption between two renames leaves a mix, which the next refresh
    detects and re-clusters.
    """
    from photree.gallery.faces.clustering import save_faiss_index  # noqa: PLC0415 - numpy, kept out of CLI startup

    live = gallery_faces_dir(gallery_dir)
    staging = staging_dir(gallery_dir, StagingKind.FACES)
    if staging.is_dir():
        shutil.rmtree(staging)
    try:
        save_faiss_index(state.index, staging / FACE_INDEX_FILE)
        _save_yaml(staging / FACE_MANIFEST_FILE, state.manifest)
        _save_yaml(staging / FACE_CLUSTERS_FILE, state.clusters)
        _save_yaml(staging / FACE_CHECKSUMS_FILE, state.checksums)
        if not live.exists():
            rename_path(staging, live)
        else:
            with replacing(live):
                if not exchange(staging, live):
                    for name in _RENAME_ORDER:
                        (staging / name).replace(live / name)
    finally:
        # The previous state, or what a failed save wrote.
        shutil.rmtree(staging, ignore_errors=True)
        prune_staging_dir(gallery_dir, StagingKind.FACES)


def compute_npz_checksum(npz_path: Path) -> str:
    """Return the SHA-256 hex digest of an ``.npz`` file."""
    h = hashlib.sha256()
    with Path(npz_path).open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()
