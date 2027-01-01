"""What the ``photree album metadata`` commands share: making an edit, saying it."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.curating import (
    CuratedEdit,
    CuratedState,
    UnlistedActivityError,
    edit_curated,
    load_curated_state,
    plan_curated_edit,
)
from photree.album.output import format_kind
from photree.album.store.metadata import load_album_metadata
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import Runtime
from photree.clihelpers.usage import usage_error
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.curated_text import CuratedLayoutError

ALBUM_DIR_OPTION = Annotated[
    Path,
    typer.Option(
        "--album-dir",
        "-a",
        help="Album directory.",
        file_okay=False,
        callback=expand_user_path(exists=True, file_okay=False),
    ),
]


def require_album(album_dir: Path, cwd: Path) -> None:
    """Exit 1 when *album_dir* is no album: a typed path could be any directory."""
    if load_album_metadata(album_dir) is None:
        shown = relative_path(album_dir, cwd)
        err_console.print(
            f"{shown} is not an album, or has no ID.\n"
            f"Run 'photree album init --album-dir \"{shown}\"' to give it one.",
            markup=False,
        )
        raise typer.Exit(code=1)


def _changes(before: CuratedState, after: CuratedState) -> list[str]:
    return [
        f"{field}: {old} -> {new}"
        for field, old, new in (
            ("kind", format_kind(before.kind), format_kind(after.kind)),
            (
                "activities",
                ", ".join(before.activities) or "(none)",
                ", ".join(after.activities) or "(none)",
            ),
        )
        if old != new
    ]


def make_edit(
    album_dir: Path,
    edit: CuratedEdit,
    *,
    dry_run: bool,
    gallery_refresh: bool,
    runtime: Runtime,
) -> None:
    """Make *edit*, print what it changed, and refresh the album's gallery."""
    cwd = runtime.cwd()
    before = load_curated_state(album_dir)
    try:
        after = (plan_curated_edit if dry_run else edit_curated)(album_dir, edit)
    except UnlistedActivityError as exc:
        msg = (
            f'The album has no activity "{exc.activity}". It has: '
            f"{', '.join(before.activities) or '(none)'}."
        )
        raise usage_error(msg, markup=False) from exc
    except CuratedLayoutError as exc:
        err_console.print(
            f"{relative_path(exc.path, cwd)} is laid out in a way photree cannot "
            "change without losing something.\nEdit it by hand.",
            markup=False,
        )
        raise typer.Exit(code=1) from exc
    changes = _changes(before, after)
    if not changes:
        typer.echo("No changes: the metadata is already up to date.")
        return
    verb = "Would update" if dry_run else "Updated"
    typer.echo(
        format_dry_run(f"{verb} {relative_path(album_dir, cwd)}", dry_run=dry_run),
    )
    typer.echo(indent("\n".join(changes)))
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [album_dir],
    )
