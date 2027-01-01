"""
The gallery refresh that follows an album command.

``album`` and ``albums`` commands work on any album directory. When the albums
they change are in a gallery, the gallery's own derived data (face clusters,
collections, ``browsable/``) goes stale with them, so each of these commands
ends by refreshing it, as the ``gallery import`` commands do. A command that
creates albums, such as ``album split``, also refreshes those outside a gallery.

The refreshes themselves belong to ``gallery/`` and ``album/batch/``, which sit
above the callers: they are reached through the runtime's ``refresh_gallery`` and
``refresh_albums`` ports, which ``photree.cli`` fills in.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

import typer

from photree.clihelpers.console import err_console
from photree.clihelpers.runtime import GalleryRefreshRequest, Runtime
from photree.clihelpers.sysdeps import refresh_deps, require_system_deps
from photree.common.fs import relative_path
from photree.common.journal import resumed_items
from photree.common.output.formatting import format_dry_run, indent
from photree.common.sysdeps import SystemDependency
from photree.foundation.gallery_metadata import find_gallery_dir
from photree.foundation.layout import ALBUMS_DIR, COLLECTIONS_DIR


def managed_gallery_of(item_dir: Path) -> Path | None:
    """
    Return the gallery that manages *item_dir*, ``None`` when none does.

    A gallery manages the albums under its ``albums/`` and the collections under
    its ``collections/``: one being filled elsewhere in the gallery's directory
    is not part of it yet.
    """
    gallery_dir = find_gallery_dir(item_dir)
    resolved = item_dir.resolve()
    return (
        gallery_dir
        if gallery_dir is not None
        and any(
            resolved.is_relative_to(gallery_dir / managed)
            for managed in (ALBUMS_DIR, COLLECTIONS_DIR)
        )
        else None
    )


def _by_gallery(items: Iterable[Path]) -> dict[Path, tuple[Path, ...]]:
    """Group the *items* a gallery manages by that gallery, in order."""
    managed = [
        (gallery_dir, item)
        for item in items
        if (gallery_dir := managed_gallery_of(item)) is not None
    ]
    return {
        gallery_dir: tuple(item for g, item in managed if g == gallery_dir)
        for gallery_dir in dict.fromkeys(g for g, _ in managed)
    }


class AlbumState(StrEnum):
    """What a command leaves for the refresh to do in the albums it changes."""

    FRESH = auto()
    """Nothing: it refreshed them itself, or touched nothing they derive."""
    STALE = auto()
    """Files were added, moved or deleted: refresh the albums first."""
    REWRITTEN = auto()
    """
    Files were rewritten in place: rebuild the browsable and JPEG directories. A
    plain refresh compares them by name, and would keep the old JPEGs.
    """


@dataclass(frozen=True)
class GalleryRefresh:
    """
    The refresh every command that changes albums or collections ends with.

    A command that changes collections, or leaves its albums
    :attr:`AlbumState.FRESH`, builds one and calls :meth:`finish`. Any other
    starts with :meth:`prepare`, before its first change, which checks the
    programs the refresh will need.
    """

    runtime: Runtime
    enabled: bool
    dry_run: bool
    leaves: AlbumState = AlbumState.FRESH
    outside_gallery: bool = False
    """Whether the changed albums no gallery manages are refreshed too."""

    @classmethod
    def prepare(
        cls,
        runtime: Runtime,
        albums: Iterable[Path],
        *,
        enabled: bool,
        dry_run: bool,
        leaves: AlbumState,
        outside_gallery: bool = False,
        deps: tuple[SystemDependency, ...] = (),
    ) -> GalleryRefresh:
        """
        Return the refresh for a command about to change *albums*.

        Exits 1 when a program is missing: one of *deps*, the command's own, or
        one that refreshing an album runs.
        """
        refresh = cls(
            runtime,
            enabled=enabled,
            dry_run=dry_run,
            leaves=leaves,
            outside_gallery=outside_gallery,
        )
        if needed := tuple(dict.fromkeys((*deps, *refresh.deps(albums)))):
            require_system_deps(needed, which=runtime.which)
        return refresh

    def deps(self, albums: Iterable[Path]) -> tuple[SystemDependency, ...]:
        """
        Return the external programs the refresh needs once *albums* changed.

        Only refreshing an album runs external programs, and an album outside a
        gallery is refreshed only with :attr:`outside_gallery`.
        """
        return (
            refresh_deps(self.runtime.image_engine)
            if (
                self.enabled
                and self.leaves is not AlbumState.FRESH
                and not self.dry_run
                and any(
                    self.outside_gallery or managed_gallery_of(a) is not None
                    for a in albums
                )
            )
            else ()
        )

    def run(self, changed: Sequence[Path]) -> bool:
        """
        Refresh each gallery that manages an item of *changed*, once.

        With :attr:`outside_gallery`, the items no gallery manages follow.

        Returns whether every refresh succeeded. A failure is reported here,
        apart from the outcome of the command, whose changes are already made.
        What an interrupted run had changed, when this one resumes it, was never
        refreshed, so it is too.
        """
        resumed = (Path(item) for item in sorted(resumed_items()))
        items = tuple(dict.fromkeys((*changed, *resumed)))
        unmanaged = (
            tuple(item for item in items if managed_gallery_of(item) is None)
            if self.outside_gallery
            else ()
        )
        # Run them all before looking: a failed gallery must not stop the next.
        outcomes = [
            self._refresh(gallery_dir, albums)
            for gallery_dir, albums in _by_gallery(items).items()
        ] + ([self._refresh_unmanaged(unmanaged)] if unmanaged else [])
        return all(outcomes)

    def finish(self, changed: Sequence[Path], *, failed: bool = False) -> None:
        """
        End the command: refresh for *changed*, then exit 1 if anything failed.

        *failed* says that the command, which reported it, failed in part.
        """
        refreshed = self.run(changed)
        if failed or not refreshed:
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
                albums=() if self.leaves is AlbumState.FRESH else albums,
                rebuild=self.leaves is AlbumState.REWRITTEN,
            ),
        )
        if not refreshed:
            err_console.print(
                "\nThe changes above were made: only the gallery refresh "
                f"failed. Fix the problem above, then run {by_hand}.",
                markup=False,
            )
        return refreshed

    def _refresh_unmanaged(self, albums: tuple[Path, ...]) -> bool:
        refresh = self.runtime.refresh_albums
        if not self.enabled or refresh is None:
            if not self.dry_run:
                cwd = self.runtime.cwd()
                commands = "\n".join(
                    indent(
                        "photree album refresh --album-dir "
                        f'"{relative_path(album, cwd)}"',
                    )
                    for album in albums
                )
                typer.echo(f"\nAlbums not refreshed. When done, run:\n{commands}")
            return True
        if self.dry_run:
            typer.echo(
                format_dry_run("\nWould refresh the changed albums.", dry_run=True),
            )
            return True

        typer.echo("")
        refreshed = refresh(self.runtime, albums)
        if not refreshed:
            err_console.print(
                "\nThe changes above were made: only the refresh of the albums "
                "failed. Fix the problem above, then run 'photree album refresh' "
                "on each album that failed.",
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
            if self.leaves is AlbumState.REWRITTEN
            else "'photree gallery refresh --gallery-dir "
            f'"{relative_path(gallery_dir, cwd)}"\''
        )
