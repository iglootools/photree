"""
The gallery refresh that follows an album command.

``album`` and ``albums`` commands work on any album directory. When the albums
they change are in a gallery, the gallery's own derived data (face clusters,
collections, ``browsable/``) goes stale with them, so each of these commands
ends by refreshing it, as the ``gallery import`` commands do.

The refresh itself belongs to ``gallery/``, which sits above the callers: it is
reached through the runtime's ``refresh_gallery`` port, which ``photree.cli``
fills in.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import typer

from photree.clihelpers.console import err_console
from photree.clihelpers.runtime import GalleryRefreshRequest, Runtime
from photree.clihelpers.sysdeps import refresh_deps, require_system_deps
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run
from photree.common.sysdeps import SystemDependency
from photree.foundation.gallery_metadata import find_gallery_dir
from photree.foundation.layout import ALBUMS_DIR


def managed_gallery_of(album_dir: Path) -> Path | None:
    """
    Return the gallery that manages *album_dir*, ``None`` when none does.

    A gallery manages what is under its ``albums/``: an album being filled
    elsewhere in the gallery's directory is not part of it yet.
    """
    gallery_dir = find_gallery_dir(album_dir)
    return (
        gallery_dir
        if gallery_dir is not None
        and album_dir.resolve().is_relative_to(gallery_dir / ALBUMS_DIR)
        else None
    )


def _albums_by_gallery(albums: Iterable[Path]) -> dict[Path, tuple[Path, ...]]:
    """Group the *albums* a gallery manages by that gallery, in order."""
    managed = [
        (gallery_dir, album_dir)
        for album_dir in albums
        if (gallery_dir := managed_gallery_of(album_dir)) is not None
    ]
    return {
        gallery_dir: tuple(album for g, album in managed if g == gallery_dir)
        for gallery_dir in dict.fromkeys(g for g, _ in managed)
    }


@dataclass(frozen=True)
class GalleryRefresh:
    """
    How a command refreshes the galleries of the albums it changes.

    *refresh_albums* is for a command that changes an album's media without
    refreshing the album: the albums are then refreshed first, since the
    gallery's data is built from theirs. *rebuild* is for one that rewrites
    files in place: a refresh compares the browsable files by name, and would
    keep the old JPEGs.
    """

    runtime: Runtime
    enabled: bool
    dry_run: bool
    refresh_albums: bool = False
    rebuild: bool = False

    def deps(self, albums: Iterable[Path]) -> tuple[SystemDependency, ...]:
        """
        Return the external programs the refresh needs once *albums* changed.

        Only refreshing an album runs external programs; outside a gallery
        nothing is refreshed, so nothing is required.
        """
        return (
            refresh_deps()
            if (
                self.enabled
                and self.refresh_albums
                and not self.dry_run
                and any(managed_gallery_of(a) is not None for a in albums)
            )
            else ()
        )

    def require_deps(self, albums: Iterable[Path]) -> None:
        """Exit 1, before any change, when refreshing *albums* lacks a program."""
        if deps := self.deps(albums):
            require_system_deps(deps, which=self.runtime.which)

    def run(self, changed: Sequence[Path]) -> bool:
        """
        Refresh each gallery that manages an album of *changed*, once.

        Returns whether every refresh succeeded. A failure is reported here,
        apart from the outcome of the command, whose changes are already made.
        """
        # Run them all before looking: a failed gallery must not stop the next.
        outcomes = [
            self._refresh(gallery_dir, albums)
            for gallery_dir, albums in _albums_by_gallery(changed).items()
        ]
        return all(outcomes)

    def run_or_exit(self, changed: Sequence[Path]) -> None:
        """Run the refresh for *changed*, and exit 1 when it failed."""
        if not self.run(changed):
            raise typer.Exit(code=1)

    def _refresh(self, gallery_dir: Path, albums: tuple[Path, ...]) -> bool:
        shown = relative_path(gallery_dir, self.runtime.cwd())
        refresh = self.runtime.refresh_gallery
        by_hand = self._commands_by_hand(gallery_dir, albums)
        if not self.enabled or refresh is None:
            if not self.dry_run:
                typer.echo(f"\nGallery not refreshed. When done, run {by_hand}.")
            return True
        if self.dry_run:
            typer.echo(
                format_dry_run(f"\nWould refresh the gallery {shown}.", dry_run=True),
            )
            return True

        typer.echo(f"\nRefreshing the gallery {shown}")
        refreshed = refresh(
            self.runtime,
            GalleryRefreshRequest(
                gallery_dir,
                albums=albums if self.refresh_albums else (),
                rebuild=self.rebuild,
            ),
        )
        if not refreshed:
            err_console.print(
                "\nThe changes to the albums were made: only the gallery refresh "
                f"failed. Fix the problem above, then run {by_hand}.",
                markup=False,
            )
        return refreshed

    def _commands_by_hand(self, gallery_dir: Path, albums: tuple[Path, ...]) -> str:
        """
        Return the commands that do what this refresh would have done.

        ``gallery refresh`` does not rebuild the JPEGs of files rewritten in
        place, so each such album is named: its refresh covers the gallery too.
        """
        cwd = self.runtime.cwd()
        return (
            ", ".join(
                "'photree album refresh --refresh-browsable --album-dir "
                f'"{relative_path(album, cwd)}"\''
                for album in albums
            )
            if self.rebuild
            else "'photree gallery refresh --gallery-dir "
            f'"{relative_path(gallery_dir, cwd)}"\''
        )
