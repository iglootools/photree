"""
Light check (naming + date collisions) run before ``album import``.

The names are the album's and those of the media sources staged in it.

The same check gates ``gallery import``, which tests collisions against the
gallery's albums. An album being filled outside the gallery cannot see those,
so here collisions are tested against the albums next to it (its siblings,
as ``album check`` does). An album already in a gallery is tested against all
of the gallery's albums, wherever they are filed: ``gallery refresh`` refuses a
date collision between any two of them.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from photree.album.importer.tasks import discover_import_tasks
from photree.album.naming import (
    check_album_naming,
    check_batch_date_collisions,
    parse_album_name,
)
from photree.album.store.album_discovery import discover_peer_albums
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules
from photree.foundation.naming import NameField, NamingIssue, check_portable_dir_name


@dataclass(frozen=True)
class ImportNamingCheck:
    """
    The outcome of the light check run before an import.

    *naming_errors* pairs each album with the issues of its name and of the media
    sources staged in it;
    *date_collisions* pairs each colliding date with the album names on it.
    """

    naming_errors: tuple[tuple[Path, tuple[NamingIssue, ...]], ...] = ()
    date_collisions: tuple[tuple[str, tuple[str, ...]], ...] = ()

    @property
    def success(self) -> bool:
        """Return whether no name is invalid and no date collides."""
        return not self.naming_errors and not self.date_collisions


def _date_collisions(
    albums: Sequence[Path],
    gallery_dir: Path | None,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """
    Collisions among *albums* and their peers that involve one of *albums*.

    Collisions between the other peers alone are left to ``albums check``: they are
    not this import's to block.
    """
    names = {a.name for a in albums}
    collisions = check_batch_date_collisions(
        [
            (p.name, parsed)
            for p in discover_peer_albums(albums, gallery_dir)
            if (parsed := parse_album_name(p.name)) is not None
        ],
    ).date_collisions
    return tuple(c for c in collisions if names & set(c[1]))


def _find_name_issues(album_dir: Path, rules: NameRules) -> tuple[NamingIssue, ...]:
    # The sources staged only: one the album already holds is the album check's.
    staged = dict.fromkeys(task.name for task in discover_import_tasks(album_dir))
    return (
        *check_album_naming(album_dir.name, rules),
        *(
            issue
            for name in staged
            for issue in check_portable_dir_name(name, NameField.MEDIA_SOURCE)
        ),
    )


def check_import_naming(
    albums: Sequence[Path],
    *,
    gallery_of: Callable[[Path], Path | None] = lambda _: None,
    name_rules_for: Callable[[Path], NameRules] = lambda _: NO_REPLACEMENTS,
) -> ImportNamingCheck:
    """
    Check the names of *albums* and their date collisions, before an import.

    *gallery_of* gives the gallery an album is in, if any, and *name_rules_for*
    its naming rules. Collisions are
    tested gallery by gallery, against the albums next to each one and those of
    its gallery, and only those involving one of *albums* are reported.
    """
    resolved = [a.resolve() for a in albums]
    galleries = {a: gallery_of(a) for a in resolved}
    return ImportNamingCheck(
        naming_errors=tuple(
            (a, issues)
            for a in albums
            if (issues := _find_name_issues(a, name_rules_for(a)))
        ),
        date_collisions=tuple(
            collision
            for gallery_dir in dict.fromkeys(galleries.values())
            for collision in _date_collisions(
                [a for a in resolved if galleries[a] == gallery_dir],
                gallery_dir,
            )
        ),
    )
