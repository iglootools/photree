"""Say what becomes of the recordings staged in albums, in to-import-gps-tracks/."""

from collections.abc import Sequence
from pathlib import Path

import typer

from photree.album.staging import GPS_IMPORT_DIR
from photree.clihelpers.console import err_console
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run
from photree.gallery.importing.gps_intake import (
    find_staged_recordings,
    take_in_recordings,
)
from photree.gallery.importing.plan import AlbumPlan
from photree.gallery.output import format_gps_intake
from photree.gps_track.batch.importer import planned_gps_import
from photree.gps_track.batch.output import format_gps_import
from photree.gps_track.output import format_link_obstacle, format_recording_error


def take_in_staged_recordings(gallery_dir: Path, cwd: Path, *, dry_run: bool) -> bool:
    """File what is staged in the gallery's albums; return whether all of it was."""
    intake = take_in_recordings(gallery_dir, dry_run=dry_run)
    if intake.imports:
        typer.echo(format_dry_run("\nRecordings to import:", dry_run=dry_run))
        typer.echo(format_gps_intake(intake, cwd))
    if not intake.success:
        err_console.print(
            "\n".join(
                [
                    f"\nLeft in {GPS_IMPORT_DIR}/:",
                    *(format_recording_error(e, cwd) for e in intake.refused),
                    *(format_link_obstacle(e, cwd) for e in intake.obstacles),
                ],
            ),
            markup=False,
        )
    return intake.success


def print_planned_recordings(
    plans: Sequence[AlbumPlan],
    gallery_dir: Path,
    cwd: Path,
    *,
    dry_run: bool,
) -> None:
    """Print, in a dry run, what importing *plans* does with what they stage."""
    files = [file for plan in plans for file in find_staged_recordings(plan.source)]
    if not dry_run or not files:
        return
    with planned_gps_import(files, gallery_dir) as planned:
        lines = [
            *(format_gps_import(done, cwd) for done in planned.imports),
            *(format_recording_error(error, cwd) for error in planned.refused),
        ]
    typer.echo(format_dry_run("\nRecordings to import:", dry_run=True))
    typer.echo("\n".join(lines))


def warn_skipped_recordings(
    skipped: Sequence[AlbumPlan],
    gallery_dir: Path,
    cwd: Path,
) -> None:
    """Warn about the recordings of albums not imported again that are not known."""
    staged = {
        plan: files
        for plan in skipped
        if (files := find_staged_recordings(plan.source))
    }
    if not staged:
        return
    files = [file for found in staged.values() for file in found]
    with planned_gps_import(files, gallery_dir) as planned:
        missing = {
            *(done.file for done in planned.imports if not done.is_known),
            *(error.path for error in planned.refused),
        }
    for plan, found in staged.items():
        if missing.isdisjoint(found):
            continue
        source, target = (
            relative_path(album / GPS_IMPORT_DIR, cwd)
            for album in (plan.source, plan.existing or plan.target)
        )
        err_console.print(
            f"The recordings in {source} are not in the gallery, since the album is "
            f"there already: move them to {target}, then run 'photree gallery "
            "refresh'.\n",
            markup=False,
        )
