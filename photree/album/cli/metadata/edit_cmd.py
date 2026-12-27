"""The ``photree album metadata edit`` command."""

from collections.abc import Collection
from pathlib import Path

import typer

from photree.album.cli.metadata.app import app
from photree.album.cli.metadata.edit_ops import (
    ALBUM_DIR_OPTION,
    make_edit,
    require_album,
)
from photree.album.curating import (
    CuratedEdit,
    CuratedState,
    count_activities,
    load_curated_state,
)
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.curated import AlbumKind
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.gallery_refresh import managed_gallery_of
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.progress import run_with_spinner
from photree.clihelpers.runtime import runtime_of
from photree.common.kebab import kebab
from photree.common.output.formatting import indent
from photree.foundation.activity import Activity

_SHOWN_ACTIVITIES = 30
"""How many of the gallery's activities are shown, the most used first."""

_NO_ACTIVITY = "none"


@app.command("edit")
@logged("album metadata edit", changes_param("album_dir"))
def edit_cmd(
    ctx: typer.Context,
    album_dir: ALBUM_DIR_OPTION = Path(),
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Ask for the kind and the activities of an album, one question at a time.

    Enter keeps what is there. The activities of the gallery's other albums are
    shown, and one that none of them has is asked about, as it may be misspelled.
    For a script, use 'photree album metadata set'.
    """
    runtime = runtime_of(ctx)
    require_album(album_dir, runtime.cwd())
    current = load_curated_state(album_dir)
    gallery_dir = managed_gallery_of(album_dir)
    known = (
        run_with_spinner(
            "Reading the activities of the gallery...",
            lambda: count_activities(discover_gallery_albums(gallery_dir)),
        )
        if gallery_dir is not None
        else count_activities([album_dir])
    )
    typer.echo(f"Album: {album_dir.resolve().name}\n")
    kind = _ask_kind(current)
    if known:
        shown = ", ".join(a for a, _ in known.most_common(_SHOWN_ACTIVITIES))
        typer.echo(f"\nActivities used in the gallery:\n{indent(shown)}")
    activities = _ask_activities(current, known)
    make_edit(
        album_dir,
        CuratedEdit(
            # Written once answered, even when it is the default: it was looked at.
            kind,
            [a for a in activities if a not in current.activities],
            [a for a in current.activities if a not in activities],
        ),
        dry_run=dry_run,
        gallery_refresh=gallery_refresh,
        runtime=runtime,
    )


def _ask_kind(current: CuratedState) -> AlbumKind:
    typer.echo(
        "Is it something that happened (event), or pictures only kept together "
        "(miscellaneous)?",
    )
    kinds = {kebab(kind): kind for kind in AlbumKind}
    while True:
        default = kebab(current.kind or AlbumKind.EVENT)
        answer = str(typer.prompt("Kind", default=default))
        matching = [k for name, k in kinds.items() if name.startswith(answer.strip())]
        if len(matching) == 1:
            return matching[0]
        typer.echo(f"Answer one of: {', '.join(kinds)}.")


def _ask_activities(
    current: CuratedState,
    known: Collection[Activity],
) -> tuple[Activity, ...]:
    while True:
        answer = str(
            typer.prompt(
                f"Activities, separated by commas ({_NO_ACTIVITY} for none)",
                default=", ".join(current.activities) or _NO_ACTIVITY,
            ),
        )
        given = tuple(
            dict.fromkeys(
                Activity(a.strip())
                for a in answer.split(",")
                if a.strip() and a.strip() != _NO_ACTIVITY
            ),
        )
        new = [a for a in given if a not in known]
        if not new or typer.confirm(
            f"No album of the gallery has {', '.join(new)}. Is it right?",
        ):
            return given
