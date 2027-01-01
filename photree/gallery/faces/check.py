"""
Gallery face cluster consistency checks.

Pure validation of the gallery-level face data against itself (cluster indices
vs. manifest) and against the per-album face caches (checksums). Returns
structured issues; the CLI layer renders them.
"""

from dataclasses import dataclass
from pathlib import Path

from photree.album.derived.faces.protocol import FACES_DIR
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.media_source import MediaSourceName
from photree.album.store.metadata import load_album_metadata
from photree.common.replacement import read_whole
from photree.foundation.ids import AlbumId, FaceClusterId
from photree.foundation.layout import PHOTREE_DIR
from photree.gallery.faces.manifest import (
    compute_npz_checksum,
    faiss_index_path,
    gallery_faces_dir,
    load_checksums,
    load_clusters,
    load_manifest,
)
from photree.gallery.faces.protocol import AlbumFaceChecksums, FaceClusteringResult


@dataclass(frozen=True)
class ClusterIndexOutOfBounds:
    """A cluster references face indices past the end of the manifest."""

    cluster_id: FaceClusterId
    count: int


@dataclass(frozen=True)
class FaceCountMismatch:
    """``clusters.yaml`` records a face count the manifest does not have."""

    recorded: int
    manifest_size: int


@dataclass(frozen=True)
class FaceIndexSizeMismatch:
    """The FAISS index holds a different number of rows than the manifest."""

    index_rows: int
    manifest_size: int


@dataclass(frozen=True)
class AlbumFaceDataNotIndexed:
    """An album's face data was never ingested into the gallery index."""

    album_dir: Path
    media_source: MediaSourceName


@dataclass(frozen=True)
class AlbumFaceDataChanged:
    """An album's face data changed since the gallery index ingested it."""

    album_dir: Path
    media_source: MediaSourceName


type FaceClusterIssue = (
    ClusterIndexOutOfBounds
    | FaceCountMismatch
    | FaceIndexSizeMismatch
    | AlbumFaceDataNotIndexed
    | AlbumFaceDataChanged
)


@dataclass(frozen=True)
class FaceClusterCheck:
    """The gallery's face clusters and the consistency issues found in them."""

    clusters: FaceClusteringResult
    issues: tuple[FaceClusterIssue, ...]

    @property
    def success(self) -> bool:
        """Whether the face clusters have no issues."""
        return not self.issues


def check_face_clusters(gallery_dir: Path) -> FaceClusterCheck | None:
    """Validate face cluster consistency, or ``None`` if nothing was clustered."""
    saved = read_whole(gallery_faces_dir(gallery_dir), lambda: _load_saved(gallery_dir))
    if saved is None:
        return None
    clusters, manifest_size = saved.clusters, saved.manifest_size
    return FaceClusterCheck(
        clusters=clusters,
        issues=(
            *_index_bounds_issues(clusters, manifest_size),
            *_face_count_issues(clusters, manifest_size),
            *_index_size_issues(saved.index_rows, manifest_size),
            *_album_checksum_issues(gallery_dir, saved.checksums),
        ),
    )


@dataclass(frozen=True)
class _Saved:
    """What the check needs of the four files a clustering saves together."""

    clusters: FaceClusteringResult
    manifest_size: int
    index_rows: int
    checksums: AlbumFaceChecksums | None


def _load_saved(gallery_dir: Path) -> _Saved | None:
    """Read the gallery's face files, or ``None`` if nothing was clustered."""
    from photree.gallery.faces.clustering import load_faiss_index  # noqa: PLC0415 - numpy, kept out of CLI startup

    manifest = load_manifest(gallery_dir)
    clusters = load_clusters(gallery_dir)
    if manifest is None or clusters is None:
        return None
    index = load_faiss_index(faiss_index_path(gallery_dir))
    return _Saved(
        clusters=clusters,
        manifest_size=len(manifest.faces),
        index_rows=index.ntotal if index is not None else 0,
        checksums=load_checksums(gallery_dir),
    )


def _index_bounds_issues(
    clusters: FaceClusteringResult,
    manifest_size: int,
) -> list[FaceClusterIssue]:
    """Clusters whose face indices fall outside the manifest."""
    return [
        ClusterIndexOutOfBounds(cluster_id=cluster.id, count=oob)
        for cluster in clusters.clusters
        for oob in [
            sum(1 for idx in cluster.face_indices if idx < 0 or idx >= manifest_size),
        ]
        if oob
    ]


def _face_count_issues(
    clusters: FaceClusteringResult,
    manifest_size: int,
) -> list[FaceClusterIssue]:
    """``clusters.face_count`` disagreeing with the manifest size."""
    return (
        [FaceCountMismatch(recorded=clusters.face_count, manifest_size=manifest_size)]
        if clusters.face_count != manifest_size
        else []
    )


def _index_size_issues(index_rows: int, manifest_size: int) -> list[FaceClusterIssue]:
    """
    Report a FAISS index whose row count differs from the manifest size.

    Row *i* of the index is face *i* of the manifest, so any difference
    misplaces every face a later refresh assigns.
    """
    return (
        [FaceIndexSizeMismatch(index_rows=index_rows, manifest_size=manifest_size)]
        if index_rows != manifest_size
        else []
    )


def _album_checksum_issues(
    gallery_dir: Path,
    stored: AlbumFaceChecksums | None,
) -> list[FaceClusterIssue]:
    """Album face data missing from, or changed since, the gallery index."""
    if stored is None:
        return []
    return [
        issue
        for album_dir in discover_gallery_albums(gallery_dir)
        for issue in _single_album_issues(album_dir, stored.albums)
    ]


def _single_album_issues(
    album_dir: Path,
    stored_albums: dict[AlbumId, dict[MediaSourceName, str]],
) -> list[FaceClusterIssue]:
    meta = load_album_metadata(album_dir)
    faces_dir = album_dir / PHOTREE_DIR / FACES_DIR
    if meta is None or not faces_dir.is_dir():
        return []
    album_checksums = stored_albums.get(meta.id, {})
    return [
        issue
        for npz_file in sorted(faces_dir.glob("*.npz"))
        for issue in [_checksum_issue(album_dir, npz_file, album_checksums)]
        if issue is not None
    ]


def _checksum_issue(
    album_dir: Path,
    npz_file: Path,
    album_checksums: dict[MediaSourceName, str],
) -> FaceClusterIssue | None:
    media_source = MediaSourceName(npz_file.stem)
    match album_checksums.get(media_source):
        case None:
            return AlbumFaceDataNotIndexed(album_dir, media_source)
        case ck if ck != compute_npz_checksum(npz_file):
            return AlbumFaceDataChanged(album_dir, media_source)
        case _:
            return None
