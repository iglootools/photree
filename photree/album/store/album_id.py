"""
Give an album its ID: decide whether it needs one, then write it.

``album init``, ``album fix --id`` and ``--new-id``, and their batch forms
share it, so a dry run reports the same decision a real run carries out.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.album.id import generate_album_id
from photree.album.store.metadata import load_album_metadata, save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.foundation.ids import AlbumId


class AlbumIdAction(StrEnum):
    """What giving an album its ID does."""

    KEEP = auto()
    """The album has an ID, and keeps it."""
    CREATE = auto()
    """The album has no ID, and gets one."""
    REPLACE = auto()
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
    ``None`` in a plan's result that would write one.
    """

    action: AlbumIdAction
    previous_id: AlbumId | None
    album_id: AlbumId | None


@dataclass(frozen=True)
class AlbumIdPlan:
    """What giving an album its ID does, and the ID it had (``None``: none)."""

    action: AlbumIdAction
    previous_id: AlbumId | None

    def result(self) -> AlbumIdResult:
        """Return the result before any ID is written: what a dry run reports."""
        return AlbumIdResult(
            self.action,
            self.previous_id,
            self.previous_id if self.action is AlbumIdAction.KEEP else None,
        )


def plan_album_id_assignment(album_dir: Path, *, replace: bool = False) -> AlbumIdPlan:
    """
    Decide whether *album_dir* gets an ID, writing nothing.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when
    ``album.yaml`` exists but cannot be read: minting a new ID over it would
    orphan every collection reference to the album.
    """
    metadata = load_album_metadata(album_dir)
    return AlbumIdPlan(
        plan_album_id(metadata, replace=replace),
        metadata.id if metadata is not None else None,
    )


def carry_out_album_id(
    album_dir: Path,
    plan: AlbumIdPlan,
    *,
    new_id: Callable[[], AlbumId] = generate_album_id,
) -> AlbumIdResult:
    """Write the ID *plan* gives the album, if any, and return the ID it has."""
    match plan.action:
        case AlbumIdAction.KEEP:
            return plan.result()
        case AlbumIdAction.CREATE | AlbumIdAction.REPLACE:
            album_id = new_id()
            save_album_metadata(album_dir, AlbumMetadata(id=album_id))
            return AlbumIdResult(plan.action, plan.previous_id, album_id)


def assign_album_id(
    album_dir: Path,
    *,
    replace: bool = False,
    new_id: Callable[[], AlbumId] = generate_album_id,
) -> AlbumIdResult:
    """
    Give *album_dir* an ID when it has none, or a new one when *replace*.

    :func:`plan_album_id_assignment`, then :func:`carry_out_album_id`; raises
    what the first does.
    """
    return carry_out_album_id(
        album_dir,
        plan_album_id_assignment(album_dir, replace=replace),
        new_id=new_id,
    )
