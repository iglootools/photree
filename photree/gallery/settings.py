"""
Create a gallery's ``.photree/gallery.yaml``, or change its settings.

``gallery init`` and ``gallery metadata set`` decide here what the file
becomes, and write it unless on a dry run, so the CLI only words the result.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from photree.foundation.gallery_metadata import (
    GALLERY_YAML,
    GalleryMetadata,
    load_gallery_metadata,
    save_gallery_metadata,
)
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.linking import LinkMode
from photree.foundation.name_rules import NameRules


def gallery_metadata_path(gallery_dir: Path) -> Path:
    """Return the path of the gallery's ``.photree/gallery.yaml``."""
    return gallery_dir / PHOTREE_DIR / GALLERY_YAML


class GalleryAlreadyInitializedError(Exception):
    """``gallery init`` on a directory whose *gallery_yaml* already exists."""

    def __init__(self, gallery_yaml: Path) -> None:
        """Build the error from the gallery's existing ``gallery.yaml``."""
        self.gallery_yaml = gallery_yaml
        super().__init__(f"gallery already initialized: {gallery_yaml}")


def plan_gallery_init(gallery_dir: Path, *, link_mode: LinkMode) -> GalleryMetadata:
    """
    Return the ``gallery.yaml`` initializing *gallery_dir* writes, writing nothing.

    Raises :class:`GalleryAlreadyInitializedError` when the gallery already
    has one: its settings change through :func:`update_gallery_settings`
    instead.
    """
    gallery_yaml = gallery_metadata_path(gallery_dir)
    if gallery_yaml.is_file():
        raise GalleryAlreadyInitializedError(gallery_yaml)
    return GalleryMetadata(link_mode=link_mode)


def init_gallery(gallery_dir: Path, *, link_mode: LinkMode) -> GalleryMetadata:
    """
    Create *gallery_dir*'s ``gallery.yaml`` with *link_mode*, and return it.

    Raises as :func:`plan_gallery_init` does.
    """
    metadata = plan_gallery_init(gallery_dir, link_mode=link_mode)
    save_gallery_metadata(gallery_dir, metadata)
    return metadata


@dataclass(frozen=True)
class GallerySettingsUpdate:
    """The gallery's settings before and after an update; equal when unchanged."""

    current: GalleryMetadata
    updated: GalleryMetadata

    @property
    def changed(self) -> bool:
        """Return whether the update changes any setting."""
        return self.updated != self.current


_NO_CHANGES: Mapping[str, str] = MappingProxyType({})


def _merged(
    current: Mapping[str, str],
    changes: Mapping[str, str],
) -> dict[str, str]:
    return {k: v for k, v in {**current, **changes}.items() if v}


def plan_gallery_settings_update(
    gallery_dir: Path,
    *,
    link_mode: LinkMode | None = None,
    faces_enabled: bool | None = None,
    face_cluster_threshold: float | None = None,
    name_replacements: Mapping[str, str] = _NO_CHANGES,
    location_replacements: Mapping[str, str] = _NO_CHANGES,
) -> GallerySettingsUpdate:
    """
    Return the settings given (``None``: not given) would make, writing nothing.

    The replacements given are added to those the gallery has, or removed when
    what replaces them is empty. Raises
    :class:`~photree.foundation.name_rules.InvalidReplacementError` when one
    cannot be used.
    """
    current = load_gallery_metadata(gallery_metadata_path(gallery_dir))
    updated = current.model_copy(
        update={
            field: value
            for field, value in {
                "link_mode": link_mode,
                "faces_enabled": faces_enabled,
                "face_cluster_threshold": face_cluster_threshold,
            }.items()
            if value is not None
        }
        | {
            "name_replacements": _merged(
                current.name_replacements,
                name_replacements,
            ),
            "location_replacements": _merged(
                current.location_replacements,
                location_replacements,
            ),
        },
    )
    # model_copy validates nothing.
    NameRules.of(updated.name_replacements, updated.location_replacements)
    return GallerySettingsUpdate(current, updated)


def update_gallery_settings(
    gallery_dir: Path,
    *,
    link_mode: LinkMode | None = None,
    faces_enabled: bool | None = None,
    face_cluster_threshold: float | None = None,
    name_replacements: Mapping[str, str] = _NO_CHANGES,
    location_replacements: Mapping[str, str] = _NO_CHANGES,
) -> GallerySettingsUpdate:
    """
    Set the settings given (``None``: not given) in *gallery_dir*'s ``gallery.yaml``.

    Writes the file only when a setting changes. Raises as
    :func:`plan_gallery_settings_update` does.
    """
    update = plan_gallery_settings_update(
        gallery_dir,
        link_mode=link_mode,
        faces_enabled=faces_enabled,
        face_cluster_threshold=face_cluster_threshold,
        name_replacements=name_replacements,
        location_replacements=location_replacements,
    )
    if update.changed:
        save_gallery_metadata(gallery_dir, update.updated)
    return update
