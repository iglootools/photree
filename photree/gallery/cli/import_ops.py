"""
The import stage of ``gallery import`` and ``gallery import-all``.

Planning, progress, result rendering and the post-import check, kept out of the
command modules so they hold only argument parsing and orchestration.
"""

from pathlib import Path

import typer

from photree.album import check as album_check
from photree.album.batch.batchcli.check import on_check_end
from photree.album.batch.index import AlbumIndex
from photree.album.check.output import album as album_output, derived as derived_output
from photree.album.derived.faces.detect import FaceAnalyzerFactory
from photree.album.id import format_album_external_id
from photree.album.refresh import RefreshFn
from photree.album.store.album_discovery import discover_potential_albums
from photree.album.store.metadata import load_album_metadata
from photree.clihelpers.console import console, err_console
from photree.clihelpers.progress import (
    BatchProgressBar,
    StageProgressBar,
    run_with_spinner,
)
from photree.clihelpers.usage import requires_option_error
from photree.collection.events.joining import read_events
from photree.common.exif import exiftool_session
from photree.common.fs import relative_path
from photree.common.journal import undone_on_failure
from photree.common.output.formatting import format_dry_run
from photree.common.sysdeps import WhichFn
from photree.foundation.gallery_metadata import resolve_name_rules
from photree.foundation.linking import LinkMode
from photree.foundation.name_rules import NameRules
from photree.gallery.cli.assignment_ops import print_assignment
from photree.gallery.cli.gps_ops import warn_skipped_recordings
from photree.gallery.cmd_handler.importer import (
    BatchImportResult,
    run_batch_import as _run_batch_import,
    run_single_import as _run_single_import,
)
from photree.gallery.cmd_handler.post_import_check import (
    run_batch_post_import_check as _run_batch_post_import_check,
)
from photree.gallery.importing.importer import AlbumImportResult
from photree.gallery.importing.plan import (
    NO_ASSIGNMENT,
    AlbumPlan,
    GalleryImportPlan,
    ImportAction,
    ImportAssignment,
    plan_imports,
)
from photree.gallery.output import (
    format_forced_losses,
    format_import_error,
    format_import_errors,
    format_import_failure_labels,
    format_lone_series,
    format_normalized_imports,
    format_skipped,
)


def plan_imports_or_exit(
    albums: list[Path],
    index: AlbumIndex,
    gallery_dir: Path,
    cwd: Path,
    *,
    reimport: bool,
    force: bool,
    compare_imported: bool = True,
    normalize_names: bool = False,
    assignment: ImportAssignment = NO_ASSIGNMENT,
) -> GalleryImportPlan:
    """
    Plan a gallery import; exit 1 if any album fails pre-import validation.

    So does an album already imported whose content changed, without *reimport*,
    unless *compare_imported* is false.
    A reimport that would lose files of the gallery fails it, unless *force*:
    those files are then listed as a warning. *force* without *reimport* is a
    usage error. With *normalize_names*, the albums whose name is not normalized
    are planned under the one that is, and listed. So is what the new
    albums go into, by *assignment* or by their series.
    """
    if force and not reimport:
        raise requires_option_error(("--force", "--reimport"))
    # Every file of an album already imported is read, which can take a while.
    plan = run_with_spinner(
        "Checking the albums to import...",
        lambda: plan_imports(
            albums,
            index,
            gallery_dir,
            reimport=reimport,
            force=force,
            compare_imported=compare_imported,
            name_rules=resolve_name_rules(gallery_dir),
            normalize_names=normalize_names,
            events=read_events(gallery_dir),
            assignment=assignment,
        ),
    )
    if plan.has_errors:
        err_console.print(format_import_errors(plan, cwd))
        raise typer.Exit(code=1)
    if plan.reimport_losses:
        err_console.print(format_forced_losses(plan.reimport_losses, cwd) + "\n")
    if plan.lone_series:
        err_console.print(format_lone_series(plan.lone_series) + "\n")
    if renamed := [p for p in plan.to_import if p.renamed]:
        console.print(format_normalized_imports(renamed, cwd) + "\n")
    print_assignment(plan.to_import, gallery_dir, index.id_to_path.values())
    return plan


def print_skipped(
    plans: list[AlbumPlan],
    gallery_dir: Path,
    cwd: Path,
    *,
    compared: bool = True,
) -> None:
    """Print the albums skipped as already imported, if any, and what they stage."""
    if not plans:
        return
    console.print(format_skipped(plans, cwd, compared=compared))
    typer.echo("")
    warn_skipped_recordings(plans, gallery_dir, cwd)


def _stage_labels(plan: AlbumPlan) -> dict[str, str]:
    copy_label = (
        "Replacing media" if plan.action is ImportAction.REIMPORT else "Copying album"
    )
    return {
        "copy": copy_label,
        "id": "Checking album ID",
        "refresh-derived": "Refreshing derived data",
    }


def run_single_import(
    plan: AlbumPlan,
    gallery_dir: Path,
    link_mode: LinkMode,
    *,
    dry_run: bool,
    analyzer_factory: FaceAnalyzerFactory | None,
    max_workers: int | None = None,
    which: WhichFn,
    refresh: RefreshFn,
    cwd: Path,
) -> AlbumImportResult:
    """Execute a single album import/reimport with stage progress bar."""
    typer.echo(
        format_dry_run(
            "Reimport:" if plan.action is ImportAction.REIMPORT else "Import:",
            dry_run=dry_run,
        ),
    )
    with StageProgressBar(total=3, labels=_stage_labels(plan)) as progress:
        try:
            with undone_on_failure():
                result = _run_single_import(
                    plan,
                    gallery_dir,
                    link_mode,
                    dry_run=dry_run,
                    analyzer_factory=analyzer_factory,
                    on_stage_start=progress.on_start,
                    on_stage_end=progress.on_end,
                    max_workers=max_workers,
                    which=which,
                    refresh=refresh,
                )
        except (ValueError, OSError) as exc:
            # Same failure set as the batch import: the importer removes its
            # staging copy, so nothing was placed in the gallery.
            err_console.print(format_import_error(exc, cwd), markup=False)
            raise typer.Exit(code=1) from exc
    return result


def print_single_import_result(
    result: AlbumImportResult,
    cwd: Path,
    *,
    dry_run: bool,
) -> None:
    """Display the import result, and what derived data it lacks, if any."""
    if not dry_run:
        meta = load_album_metadata(result.target_dir)
        if meta is not None:
            typer.echo(f"Album ID: {format_album_external_id(meta.id)}")
    typer.echo(f"Target: {relative_path(result.target_dir, cwd)}")

    if not result.complete:
        err_console.print(
            "The album imported, but its derived data is incomplete:\n"
            + derived_output.derived_failures_report(
                result.jpeg_failures,
                result.face_failures,
                str(relative_path(result.target_dir, cwd)),
            ),
        )


def post_import_check(
    target_dir: Path,
    cwd: Path,
    *,
    link_mode: LinkMode,
    which: WhichFn,
) -> bool:
    """
    Run the preflight check on a freshly imported album; return whether it passed.

    *link_mode* is the one the import ran with, so a ``--link-mode`` override
    is checked as such rather than against the gallery's default.
    """
    typer.echo("\nPost-Import Check:")
    with exiftool_session(which=which) as exiftool:
        check_result = album_check.run_album_check(
            target_dir,
            exiftool=exiftool,
            link_mode=link_mode,
            name_rules=resolve_name_rules(target_dir),
        )
    target_display = str(relative_path(target_dir, cwd))
    console.print(
        album_output.format_album_preflight_checks(
            check_result,
            album_dir=target_display,
        ),
    )
    if not check_result.success:
        err_console.print(
            "\nTo investigate, run 'photree album check --album-dir "
            f'"{target_display}"\'.',
            markup=False,
        )
    return check_result.success


def resolve_import_all_albums(
    base_dir: Path | None,
    album_dirs: list[Path] | None,
    *,
    cwd: Path,
) -> tuple[list[Path], list[Path]]:
    """
    Resolve album list for batch import from --dir or --album-dir.

    Returns ``(albums, skipped)``. When --dir is used, the scan is
    recursive: *albums* are directories with at least one media source,
    and *skipped* are non-album directories traversed during the walk.
    When --album-dir is used, *skipped* is always empty — the user picked
    those directories explicitly.
    """
    if album_dirs is not None:
        return (album_dirs, [])

    scan_dir = base_dir if base_dir is not None else cwd
    return discover_potential_albums(scan_dir)


def run_batch_import(
    plans: list[AlbumPlan],
    gallery_dir: Path,
    link_mode: LinkMode,
    *,
    dry_run: bool,
    analyzer_factory: FaceAnalyzerFactory | None,
    max_workers: int | None = None,
    which: WhichFn,
    refresh: RefreshFn,
    cwd: Path,
) -> BatchImportResult:
    """Execute batch import/reimport with progress bar."""
    with BatchProgressBar(
        total=len(plans),
        description="Importing",
        done_description="import",
    ) as progress:
        return _run_batch_import(
            plans,
            gallery_dir,
            link_mode,
            dry_run=dry_run,
            analyzer_factory=analyzer_factory,
            max_workers=max_workers,
            which=which,
            refresh=refresh,
            on_start=progress.on_start,
            on_end=lambda name, outcome: progress.on_end(
                name,
                success=outcome.failure is None,
                error_labels=(
                    format_import_failure_labels(outcome.failure, cwd)
                    if outcome.failure
                    else ()
                ),
            ),
        )


def run_batch_post_import_check(
    imported_targets: list[Path],
    cwd: Path,
    *,
    link_mode: LinkMode,
    name_rules: NameRules,
    which: WhichFn,
) -> list[Path]:
    """
    Run post-import checks on all imported albums.

    The albums are checked against *link_mode*, the one the import ran with
    (a ``--link-mode`` override, else the gallery's). Returns the list of
    albums that failed checking.
    """
    with BatchProgressBar(
        total=len(imported_targets),
        description="Checking",
        done_description="check",
    ) as check_progress:
        return _run_batch_post_import_check(
            imported_targets,
            link_mode=link_mode,
            name_rules=name_rules,
            which=which,
            display_fn=lambda p: str(relative_path(p, cwd)),
            on_start=check_progress.on_start,
            on_end=on_check_end(check_progress),
        )
