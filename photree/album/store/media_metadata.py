"""
Media metadata I/O — per-media-source ID mappings.

Each media source gets its own YAML file under ``.photree/media-ids/``:

.. code-block:: text

    .photree/media-ids/
      main.yaml
      bruno.yaml
"""

from pathlib import Path

from pydantic import Field

from photree.album.store.media_source import MediaKey, MediaSourceName
from photree.album.store.protocol import MEDIA_IDS_DIR
from photree.common.filechanges import delete_path, make_dirs
from photree.foundation.ids import MediaId
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    InvalidMetadataError,
    MetadataErrorKind,
    load_yaml_mapping,
    validate_metadata,
    write_yaml,
)
from photree.foundation.model import PhotreeModel


class MediaSourceMediaMetadata(PhotreeModel):
    """The media IDs of one media source's images and videos."""

    images: dict[MediaId, MediaKey] = Field(
        default_factory=dict,
        description="UUID -> key (image number for iOS, stem for std).",
    )
    videos: dict[MediaId, MediaKey] = Field(
        default_factory=dict,
        description="UUID -> key (image number for iOS, stem for std).",
    )


class MediaMetadata(PhotreeModel):
    """The media IDs of an album, by media source name."""

    media_sources: dict[MediaSourceName, MediaSourceMediaMetadata] = Field(
        default_factory=dict,
        description="Media source name -> media ID mappings.",
    )


def _media_ids_dir(album_dir: Path) -> Path:
    return album_dir / PHOTREE_DIR / MEDIA_IDS_DIR


def _source_path(album_dir: Path, source_name: MediaSourceName) -> Path:
    return _media_ids_dir(album_dir) / f"{source_name}.yaml"


def _load_source_file(path: Path) -> MediaSourceMediaMetadata:
    """Read one ``media-ids/{name}.yaml`` file that is known to exist."""
    raw = load_yaml_mapping(path)
    if raw is None:
        # Only reachable if the file vanished between the glob and the read.
        raise InvalidMetadataError(path, MetadataErrorKind.DISAPPEARED)
    return validate_metadata(path, MediaSourceMediaMetadata, raw)


def load_media_metadata(album_dir: Path) -> MediaMetadata | None:
    """
    Load the media IDs, or return ``None`` when there is no media-ids file at all.

    A file that is present but unreadable raises
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` rather than being
    skipped: dropping it would make the next refresh mint fresh UUIDs for every
    media item of that source, breaking collection references.
    """
    ids_dir = _media_ids_dir(album_dir)
    sources = (
        {
            MediaSourceName(path.stem): _load_source_file(path)
            for path in sorted(ids_dir.glob("*.yaml"))
        }
        if ids_dir.is_dir()
        else {}
    )
    return MediaMetadata(media_sources=sources) if sources else None


def save_media_metadata(album_dir: Path, metadata: MediaMetadata) -> None:
    """
    Write one ``media-ids/{name}.yaml`` per media source of *metadata*.

    Creates the directory when missing and deletes the files of media sources
    that *metadata* no longer holds.
    """
    ids_dir = _media_ids_dir(album_dir)
    make_dirs(ids_dir)

    existing_files = {p.stem for p in ids_dir.glob("*.yaml")}
    for stale in existing_files - set(metadata.media_sources.keys()):
        delete_path(ids_dir / f"{stale}.yaml")

    for name, source_meta in metadata.media_sources.items():
        write_yaml(
            _source_path(album_dir, name),
            source_meta.model_dump(by_alias=True, mode="json"),
        )
