"""
Gallery metadata (``.photree/gallery.yaml``) and gallery resolution.

These gallery-specific types live in the foundation layer rather than in the
gallery package because the album and albums CLIs resolve the gallery's link
mode too, and the gallery package imports from album: placing them here keeps
the package graph acyclic.
"""

from pathlib import Path

from pydantic import Field, model_validator

from photree.common.filechanges import make_dirs
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.linking import LinkMode
from photree.foundation.metadata_io import (
    InvalidMetadataError,
    MetadataErrorKind,
    load_yaml_mapping,
    validate_metadata,
    write_yaml,
)
from photree.foundation.model import PhotreeModel
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules

GALLERY_YAML = "gallery.yaml"

LINK_MODE_DESCRIPTION = (
    "How refresh and import create the browsable files: hardlink, symlink, or "
    "copy. Exports do not use it."
)
"""What ``link-mode`` decides, for the field and the options that set it."""


class GalleryMetadata(PhotreeModel):
    """Gallery-wide metadata stored in ``.photree/gallery.yaml``."""

    link_mode: LinkMode = Field(
        default=LinkMode.HARDLINK,
        description=LINK_MODE_DESCRIPTION,
    )
    faces_enabled: bool = Field(
        default=True,
        description=(
            "Run face detection and clustering when refresh and import build "
            "derived data. detect-faces and cluster-faces still run when asked."
        ),
    )
    face_cluster_threshold: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "Cosine distance threshold for face clustering (0.0-1.0). "
            "Lower = stricter (fewer merges). Default: 0.45 when not set."
        ),
    )
    name_replacements: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Words to replace in the series, title and location of album and "
            "collection names, such as National Park: NP."
        ),
    )
    location_replacements: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Places to replace in locations, each a whole element between "
            "commas, such as Alberta: AB."
        ),
    )

    @model_validator(mode="after")
    def _require_valid_replacements(self) -> GalleryMetadata:
        NameRules.of(self.name_replacements, self.location_replacements)
        return self

    @property
    def name_rules(self) -> NameRules:
        """Return the gallery's own naming rules."""
        return NameRules.of(self.name_replacements, self.location_replacements)


def save_gallery_metadata(gallery_dir: Path, metadata: GalleryMetadata) -> None:
    """Write :class:`GalleryMetadata` to ``.photree/gallery.yaml``."""
    photree_dir = gallery_dir / PHOTREE_DIR
    make_dirs(photree_dir)
    write_yaml(
        photree_dir / GALLERY_YAML,
        metadata.model_dump(by_alias=True, mode="json"),
    )


def load_gallery_metadata(gallery_yaml_path: Path) -> GalleryMetadata:
    """
    Read a ``gallery.yaml`` file and return :class:`GalleryMetadata`.

    Raises :class:`InvalidMetadataError` if the file is missing or malformed:
    callers reach this only after resolution found the file, so absence here
    is as much a corruption as bad content.
    """
    raw = load_yaml_mapping(gallery_yaml_path)
    if raw is None:
        raise InvalidMetadataError(gallery_yaml_path, MetadataErrorKind.MISSING)
    return validate_metadata(gallery_yaml_path, GalleryMetadata, raw)


class GalleryNotFoundError(ValueError):
    """
    No ``.photree/gallery.yaml`` was found.

    ``explicit`` is the ``--gallery-dir`` that was given (``None`` when the
    search walked up from ``searched_from``). The message stays free of CLI
    advice and absolute-path formatting: the CLI layer renders both.
    """

    def __init__(self, *, explicit: Path | None, searched_from: Path) -> None:
        """Build the error from the ``--gallery-dir`` given or the search's start."""
        self.explicit = explicit
        self.searched_from = searched_from
        super().__init__(
            f"No gallery metadata found at {explicit / PHOTREE_DIR / GALLERY_YAML}"
            if explicit is not None
            else f"No gallery metadata ({PHOTREE_DIR}/{GALLERY_YAML}) found in "
            f"{searched_from} or its parent directories",
        )


def resolve_gallery_dir(explicit: Path | None, *, start_dir: Path) -> Path:
    """
    Resolve the gallery root directory.

    Resolution order: explicit path > walk up from *start_dir* (the CLI passes
    its working directory) looking for ``.photree/gallery.yaml``.

    Raises :class:`GalleryNotFoundError` if no gallery metadata is found.
    """
    current = start_dir.resolve()
    if explicit is not None:
        if not (explicit / PHOTREE_DIR / GALLERY_YAML).is_file():
            raise GalleryNotFoundError(explicit=explicit, searched_from=current)
        return explicit

    try:
        return next(
            d
            for d in (current, *current.parents)
            if (d / PHOTREE_DIR / GALLERY_YAML).is_file()
        )
    except StopIteration:
        raise GalleryNotFoundError(explicit=None, searched_from=current) from None


def find_gallery_dir(start_dir: Path) -> Path | None:
    """Return the gallery holding *start_dir*, ``None`` when there is none."""
    try:
        return resolve_gallery_dir(None, start_dir=start_dir)
    except GalleryNotFoundError:
        return None


def resolve_gallery_metadata(start_dir: Path) -> GalleryMetadata | None:
    """
    Walk up from *start_dir* looking for ``.photree/gallery.yaml``.

    Returns the first :class:`GalleryMetadata` found, or ``None``.
    """
    gallery_dir = find_gallery_dir(start_dir)
    return (
        load_gallery_metadata(gallery_dir / PHOTREE_DIR / GALLERY_YAML)
        if gallery_dir is not None
        else None
    )


def resolve_link_mode(explicit: LinkMode | None, start_dir: Path) -> LinkMode:
    """Resolve link mode: explicit CLI arg > gallery.yaml > hardcoded default."""
    if explicit is not None:
        return explicit
    gallery = resolve_gallery_metadata(start_dir)
    return gallery.link_mode if gallery else LinkMode.HARDLINK


def resolve_faces_enabled(start_dir: Path) -> bool:
    """
    Return whether refresh and import detect faces for albums under *start_dir*.

    The gallery holding *start_dir* decides through ``faces-enabled``; an
    album outside any gallery detects faces, the field's default.
    """
    gallery = resolve_gallery_metadata(start_dir)
    return gallery.faces_enabled if gallery else True


def resolve_name_rules(start_dir: Path) -> NameRules:
    """Return the naming rules of the gallery holding *start_dir*, if any."""
    gallery = resolve_gallery_metadata(start_dir)
    return gallery.name_rules if gallery is not None else NO_REPLACEMENTS
