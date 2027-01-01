"""Find what is wrong with the people of a gallery, its groups and its albums."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

from photree.album.people.groups import load_people_groups, people_groups_path
from photree.album.people.register import load_album_people, load_people, people_path
from photree.foundation.ids import PersonId
from photree.foundation.metadata_io import InvalidMetadataError, read_or_none


@dataclass(frozen=True)
class PeopleIssue:
    """
    A person of the file at *path* whom the gallery does not have.

    *error* is set instead of *person* when the file cannot be read.
    """

    path: Path
    person: str = ""
    error: InvalidMetadataError | None = None


def _check_album(
    album_dir: Path,
    known: Collection[PersonId] | None,
) -> list[PeopleIssue]:
    path = people_path(album_dir)
    try:
        people = load_album_people(album_dir)
    except InvalidMetadataError as exc:
        return [PeopleIssue(path, error=exc)]
    return [
        PeopleIssue(path, p) for p in people if known is not None and p not in known
    ]


def check_people(
    gallery_dir: Path,
    album_dirs: Iterable[Path],
) -> tuple[PeopleIssue, ...]:
    """
    Find what is wrong with the people of the gallery, and of *album_dirs*.

    When the gallery's file cannot be read, nobody of an album is reported as
    unknown: that would be everyone.
    """
    try:
        known = load_people(gallery_dir)
    except InvalidMetadataError as exc:
        return (
            PeopleIssue(people_path(gallery_dir), error=exc),
            *(i for d in album_dirs for i in _check_album(d, None)),
        )
    return tuple(i for d in album_dirs for i in _check_album(d, known))


def check_people_groups(gallery_dir: Path) -> tuple[PeopleIssue, ...]:
    """
    Find what is wrong with the groups: who the gallery does not have, once each.

    Nobody is reported when the people of the gallery cannot be read: that would
    be everyone, and that file has an issue of its own.
    """
    path = people_groups_path(gallery_dir)
    try:
        groups = load_people_groups(gallery_dir)
    except InvalidMetadataError as exc:
        return (PeopleIssue(path, error=exc),)
    known = read_or_none(load_people, gallery_dir)
    unknown = {p for g in groups for p in g.people if known is not None} - set(
        known or (),
    )
    return tuple(PeopleIssue(path, p) for p in sorted(unknown))
