"""
Where a collection refresh moves a collection through, hidden from discovery.

A refresh renames implicit collections through
``<gallery>/.photree/staging/moving/<id>/<name>``, so a case-only rename and one
collection taking another's vacated name both work. Collection discovery never
enters ``.photree/``, so a collection an interrupted refresh left there is
invisible to every command: the path is defined here, below the refresh that
moves collections and the check that reports them, with
:func:`find_stranded_collection_moves`, which finds them.
"""

from dataclasses import dataclass
from pathlib import Path

from photree.collection.naming import collection_target_dir
from photree.foundation.staging import StagingKind, staged_nested_dirs, staging_dir


def moving_dir(gallery_dir: Path, collection_dir: Path, collection_id: str) -> Path:
    """
    Return where a refresh moves *collection_dir* through.

    Keyed by the collection's ID, since two collections may share a name in
    different years; the collection keeps its name inside, so one a killed
    refresh leaves there says where it belongs.
    """
    return (
        staging_dir(gallery_dir, StagingKind.MOVING)
        / collection_id
        / collection_dir.name
    )


@dataclass(frozen=True)
class StrandedCollectionMove:
    """A collection a refresh left in the staging area, and where it belongs."""

    path: Path
    target: Path


def find_stranded_collection_moves(
    gallery_dir: Path,
) -> tuple[StrandedCollectionMove, ...]:
    """
    Return the collections still in the staging area, each with where it belongs.

    A refresh moves each collection it renames to the staging area, then to
    its new path, and moves them back when it fails; one still there means
    the rollback failed or the refresh was killed. It belongs back under its
    name, in ``collections/`` under the start year of its date, as a refresh
    places it.
    """
    return tuple(
        StrandedCollectionMove(staged, collection_target_dir(gallery_dir, staged.name))
        for staged in staged_nested_dirs(gallery_dir, StagingKind.MOVING)
    )
