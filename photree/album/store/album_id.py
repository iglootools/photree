"""
Give an album its ID: decide whether it needs one, then write it.

``album init``, ``album fix --id`` and ``--new-id``, and their batch forms
share it, so a dry run reports the same decision a real run carries out.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from photree.album.id import generate_album_id
from photree.album.store.metadata import load_album_metadata, save_album_metadata
from photree.album.store.protocol import AlbumMetadata


class AlbumIdAction(StrEnum):
    """What giving an album its ID does."""

    KEEP = "keep"
    """The album has an ID, and keeps it."""
    CREATE = "create"
    """The album has no ID, and gets one."""
    REPLACE = "replace"
    """The album has an ID, and gets a new one."""


def plan_album_id(metadata: AlbumMetadata | None, *, replace: bool) -> AlbumIdAction:
    """
    Decide what an album with *metadata* (``None``: no ``album.yaml``) needs.

    *replace* gives an album that has an ID a new one.
    """
    match (metadata, replace):
        case (None, _):
            return AlbumIdAction.CREATE
        case (AlbumMetadata(), True):
            return AlbumIdAction.REPLACE
        case (AlbumMetadata(), False):
            return AlbumIdAction.KEEP


@dataclass(frozen=True)
class AlbumIdResult:
    """
    What giving an album its ID decided, and the ID it has afterwards.

    *previous_id* is the ID the album had, if any. *album_id* is the ID it
    has now: the previous one when kept, the new one when written, and
    ``None`` on a dry run that would write one.
    """

    action: AlbumIdAction
    previous_id: str | None
    album_id: str | None


def assign_album_id(
    album_dir: Path,
    *,
    replace: bool = False,
    dry_run: bool = False,
    new_id: Callable[[], str] = generate_album_id,
) -> AlbumIdResult:
    """
    Give *album_dir* an ID when it has none, or a new one when *replace*.

    A dry run decides and writes nothing. Raises
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` when
    ``album.yaml`` exists but cannot be read: minting a new ID over it would
    orphan every collection reference to the album.
    """
    metadata = load_album_metadata(album_dir)
    previous_id = metadata.id if metadata is not None else None
    action = plan_album_id(metadata, replace=replace)
    match (action, dry_run):
        case (AlbumIdAction.KEEP, _):
            return AlbumIdResult(action, previous_id, previous_id)
        case (_, True):
            return AlbumIdResult(action, previous_id, None)
        case _:
            album_id = new_id()
            save_album_metadata(album_dir, AlbumMetadata(id=album_id))
            return AlbumIdResult(action, previous_id, album_id)
