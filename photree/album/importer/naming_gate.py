"""
Light check (naming + date collisions) run before ``album import``.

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

from photree.album.naming import (
    NamingIssue,
    check_album_naming,
    check_batch_date_collisions,
    parse_album_name,
)
from photree.album.store.album_discovery import discover_albums, discover_gallery_albums


@dataclass(frozen=True)
class ImportNamingCheck:
    """
    The outcome of the light check run before an import.

    *naming_errors* pairs each badly named album with its issues;
    *date_collisions* pairs each colliding date with the album names on it.
    """

    naming_errors: tuple[tuple[Path, tuple[NamingIssue, ...]], ...] = ()
    date_collisions: tuple[tuple[str, tuple[str, ...]], ...] = ()

    @property
    def success(self) -> bool:
        """Return whether no album name is invalid and no date collides."""
        return not self.naming_errors and not self.date_collisions


def _peers(albums: Sequence[Path], gallery_dir: Path | None) -> list[Path]:
    """Return *albums*, their siblings and their gallery's albums, deduplicated."""
    parents = dict.fromkeys(a.parent for a in albums)
    return list(
        dict.fromkeys(
            [
                *albums,
                *(peer for parent in parents for peer in discover_albums(parent)),
                *(
                    discover_gallery_albums(gallery_dir)
                    if gallery_dir is not None
                    else ()
                ),
            ],
        ),
    )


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
            for p in _peers(albums, gallery_dir)
            if (parsed := parse_album_name(p.name)) is not None
        ],
    ).date_collisions
    return tuple(c for c in collisions if names & set(c[1]))


def check_import_naming(
    albums: Sequence[Path],
    *,
    gallery_of: Callable[[Path], Path | None] = lambda _: None,
) -> ImportNamingCheck:
    """
    Check the names of *albums* and their date collisions, before an import.

    *gallery_of* gives the gallery an album is in, if any. Collisions are
    tested gallery by gallery, against the albums next to each one and those of
    its gallery, and only those involving one of *albums* are reported.
    """
    resolved = [a.resolve() for a in albums]
    galleries = {a: gallery_of(a) for a in resolved}
    return ImportNamingCheck(
        naming_errors=tuple(
            (a, issues) for a in albums if (issues := check_album_naming(a.name))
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
