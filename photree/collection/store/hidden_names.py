"""
Where a collection refresh moves a collection through, hidden from discovery.

A refresh renames implicit collections through
``<gallery>/.photree/staging/moving/<id>/<name>``, so a case-only rename and one
collection taking another's vacated name both work.
"""

from pathlib import Path

from photree.foundation.ids import CollectionId
from photree.foundation.staging import StagingKind, staging_dir


def moving_dir(
    gallery_dir: Path,
    collection_dir: Path,
    collection_id: CollectionId,
) -> Path:
    """
    Return where a refresh moves *collection_dir* through.

    Keyed by the collection's ID, since two collections may share a name in
    different years; the collection keeps its name inside, so one left there
    says where it belongs.
    """
    return (
        staging_dir(gallery_dir, StagingKind.MOVING)
        / collection_id
        / collection_dir.name
    )
