"""Read and write a collection's ``.photree/collection.yaml``."""

from pathlib import Path

from photree.collection.store.protocol import COLLECTION_YAML, CollectionMetadata
from photree.common.filechanges import delete_path, make_dirs, remove_empty_dir
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    load_yaml_mapping,
    validate_metadata,
    write_yaml,
)


def load_collection_metadata(collection_dir: Path) -> CollectionMetadata | None:
    """
    Read ``.photree/collection.yaml``, or ``None`` if missing.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when the file
    exists but is unreadable: treating a corrupt file as absent would let
    ``collection init`` mint a new ID and orphan every reference to the old one.
    """
    path = collection_dir / PHOTREE_DIR / COLLECTION_YAML
    raw = load_yaml_mapping(path)
    return validate_metadata(path, CollectionMetadata, raw) if raw is not None else None


def save_collection_metadata(
    collection_dir: Path,
    metadata: CollectionMetadata,
) -> None:
    """Write :class:`CollectionMetadata` to ``.photree/collection.yaml``."""
    photree_dir = collection_dir / PHOTREE_DIR
    make_dirs(photree_dir)
    write_yaml(
        photree_dir / COLLECTION_YAML,
        metadata.model_dump(by_alias=True, mode="json"),
    )


def remove_collection_metadata(collection_dir: Path) -> None:
    """
    Delete ``.photree/collection.yaml``, then ``.photree/`` if it is left empty.

    The directory stops being a collection; nothing else in it is touched.
    """
    photree_dir = collection_dir / PHOTREE_DIR
    delete_path(photree_dir / COLLECTION_YAML)
    if not any(photree_dir.iterdir()):
        remove_empty_dir(photree_dir)
