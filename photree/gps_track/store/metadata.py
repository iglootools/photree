"""Read and write a GPS track's ``.photree/gps-track.yaml``."""

from pathlib import Path

from photree.common.filechanges import make_dirs
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    load_yaml_mapping,
    validate_metadata,
    write_yaml,
)
from photree.gps_track.store.protocol import GPS_TRACK_YAML, GpsTrackMetadata


def gps_track_metadata_path(gps_track_dir: Path) -> Path:
    """Return where the metadata of *gps_track_dir* is."""
    return gps_track_dir / PHOTREE_DIR / GPS_TRACK_YAML


def load_gps_track_metadata(gps_track_dir: Path) -> GpsTrackMetadata | None:
    """
    Read ``.photree/gps-track.yaml``, or ``None`` if missing.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when the
    file exists but is unusable: taking it for a missing one would give the
    track new IDs, and break every link to it.
    """
    path = gps_track_metadata_path(gps_track_dir)
    raw = load_yaml_mapping(path)
    return validate_metadata(path, GpsTrackMetadata, raw) if raw is not None else None


def save_gps_track_metadata(gps_track_dir: Path, metadata: GpsTrackMetadata) -> None:
    """Write *metadata* to ``.photree/gps-track.yaml``."""
    path = gps_track_metadata_path(gps_track_dir)
    make_dirs(path.parent)
    write_yaml(
        path,
        metadata.model_dump(by_alias=True, mode="json", exclude_defaults=True),
    )
