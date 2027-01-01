"""The ``photree gallery rename-activity`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    GALLERY_DIR_OPTION,
    GALLERY_REFRESH_OPTION,
)
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import usage_error
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.activity import Activity
from photree.foundation.curated_text import CuratedLayoutError
from photree.foundation.layout import COLLECTIONS_DIR
from photree.gallery.activities import (
    ActivityRenameError,
    ActivityRenameErrorKind,
    apply_activity_rename,
    plan_activity_rename_everywhere,
)
from photree.gallery.cli.app import app


@app.command("rename-activity")
@logged("gallery rename-activity", changes_gallery)
def rename_activity_cmd(
    ctx: typer.Context,
    old: Annotated[
        str,
        typer.Argument(help="Activity to rename, as list-activities shows it."),
    ],
    new: Annotated[
        str,
        typer.Argument(help="Its new name, or the activity to merge it into."),
    ],
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Give an activity another name, or merge it into another one.

    It changes in the albums, events and GPS tracks that have it, and in the
    themes that look for it or exclude it. What has both activities keeps one.
    An activity that a GPS track recorded cannot be renamed, as the recording
    would still say it. The gallery is then refreshed.
    """
    new = new.strip()
    if not new or new == old:
        msg = "Give the activity a new name, that is not empty."
        raise usage_error(msg)
    before, after = Activity(old), Activity(new)
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    try:
        plan = plan_activity_rename_everywhere(resolved, before, after)
    except ActivityRenameError as exc:
        err_console.print(_format_error(exc, before, after, cwd), markup=False)
        raise typer.Exit(code=1) from exc
    except CuratedLayoutError as exc:
        err_console.print(
            f"{relative_path(exc.path, cwd)} is laid out in a way photree cannot "
            "change without losing something.\nEdit it by hand.",
            markup=False,
        )
        raise typer.Exit(code=1) from exc

    if not dry_run:
        apply_activity_rename(plan)
    verb = "Would rename" if dry_run else "Renamed"
    typer.echo(
        format_dry_run(
            f"{verb} {old} to {new} in {len(plan.albums)} album(s), "
            f"{len(plan.collections)} collection(s) and "
            f"{len(plan.gps_tracks)} GPS track(s).",
            dry_run=dry_run,
        ),
    )
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [resolved / COLLECTIONS_DIR],
    )


def _format_error(
    error: ActivityRenameError,
    old: Activity,
    new: Activity,
    cwd: Path,
) -> str:
    shown = [indent(str(relative_path(d, cwd))) for d in error.directories]
    match error.kind:
        case ActivityRenameErrorKind.UNUSED:
            return (
                f'Nothing has the activity "{old}". Run \'photree gallery '
                "list-activities' to see those in use."
            )
        case ActivityRenameErrorKind.RECORDED:
            return "\n".join(
                [f'These GPS tracks recorded "{old}", and would still say it:', *shown],
            )
        case ActivityRenameErrorKind.EXCLUDED:
            return "\n".join(
                [
                    (
                        f'These themes would both look for "{new}" and exclude it. '
                        "Change their filter first:"
                    ),
                    *shown,
                ],
            )
