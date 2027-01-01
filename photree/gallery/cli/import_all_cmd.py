"""The ``photree gallery import-all`` command."""

from dataclasses import replace
from pathlib import Path
from typing import Annotated

import typer

from photree.album.cli.runtime import album_runtime_of
from photree.album.cli.unsupported import warn_unsupported_images
from photree.clihelpers.commands import Changes, Params, changes_gallery, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    GALLERY_DIR_OPTION,
    GALLERY_REFRESH_OPTION,
    LINK_MODE_OPTION,
    NORMALIZE_NAMES_IMPORT_OPTION,
    REIMPORT_FORCE_OPTION,
    REIMPORT_OPTION,
)
from photree.clihelpers.paths import expand_user_path, expand_user_paths
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.sysdeps import import_deps, require_system_deps
from photree.clihelpers.usage import mutually_exclusive_error
from photree.common.fs import relative_path
from photree.common.journal import is_item_done, resumed_items
from photree.common.output.formatting import format_dry_run, indent, markup_escape
from photree.common.sysdeps import WhichFn
from photree.foundation.gallery_metadata import (
    resolve_faces_enabled,
    resolve_link_mode,
    resolve_name_rules,
)
from photree.foundation.linking import LinkMode
from photree.foundation.name_rules import NameRules
from photree.gallery.cli.app import app
from photree.gallery.cli.assignment_ops import (
    ACTIVITY_OPTION,
    EVENT_ACTIVITY_OPTION,
    EVENT_OPTION,
    SELECTION_OPTION,
    refresh_after_import,
    resolve_assignment_or_exit,
)
from photree.gallery.cli.gps_ops import print_planned_recordings
from photree.gallery.cli.import_ops import (
    plan_imports_or_exit,
    print_skipped,
    resolve_import_all_albums,
    run_batch_import,
    run_batch_post_import_check,
)
from photree.gallery.cli.index_ops import build_index_or_exit
from photree.gallery.cmd_handler.importer import BatchImportResult
from photree.gallery.importing.plan import AlbumPlan
from photree.gallery.output import (
    format_import_all_summary,
    import_all_failed,
)


def _changes(params: Params, cwd: Path) -> Changes:
    sources, _ = resolve_import_all_albums(
        params["base_dir"],
        params["album_dirs"],
        cwd=cwd,
    )
    return replace(changes_gallery(params, cwd), reads=tuple(sources))


@app.command("import-all")
@logged("gallery import-all", _changes)
def import_all_cmd(
    ctx: typer.Context,
    base_dir: Annotated[
        Path | None,
        typer.Option(
            "--dir",
            "-d",
            help="Base directory to scan for album subdirectories.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = None,
    album_dirs: Annotated[
        list[Path] | None,
        typer.Option(
            "--album-dir",
            "-a",
            help="Album directory to import (repeatable).",
            file_okay=False,
            callback=expand_user_paths(exists=True, file_okay=False),
        ),
    ] = None,
    gallery_dir: GALLERY_DIR_OPTION = None,
    link_mode: LINK_MODE_OPTION = None,
    *,
    event: EVENT_OPTION = None,
    event_activity: EVENT_ACTIVITY_OPTION = None,
    selection: SELECTION_OPTION = None,
    activity: ACTIVITY_OPTION = None,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
    reimport: REIMPORT_OPTION = False,
    force: REIMPORT_FORCE_OPTION = False,
    normalize_names: NORMALIZE_NAMES_IMPORT_OPTION = False,
    skip_imported: Annotated[
        bool,
        typer.Option(
            "--skip-imported",
            help=(
                "Skip every already-imported album without comparing it with the "
                "gallery, even when its content changed."
            ),
        ),
    ] = False,
) -> None:
    """
    Batch import album directories into the gallery.

    Either scan --dir for immediate subdirectories, or provide explicit
    album directories via --album-dir (repeatable). Copies each album to
    <gallery>/albums/YYYY/<album-name>/, generates missing IDs, refreshes
    JPEGs, and runs gallery-wide checks. An already-imported album is skipped when
    its content is the same as in the gallery; when it is not, nothing is
    imported unless --reimport or --skip-imported is given. The gallery (face
    clusters, collections, browsable/) is refreshed once at the end.
    """
    runtime = album_runtime_of(ctx)
    cwd = runtime.cwd()
    which = runtime.which
    if base_dir is not None and album_dirs is not None:
        raise mutually_exclusive_error(("--dir", "--album-dir"))
    if reimport and skip_imported:
        raise mutually_exclusive_error(("--reimport", "--skip-imported"))

    require_system_deps(import_deps(runtime.image_engine), which=which)

    resolved_gallery = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    resolved_lm = resolve_link_mode(link_mode, resolved_gallery)

    albums = _resolve_albums_or_exit(base_dir, album_dirs, cwd)
    assignment = resolve_assignment_or_exit(
        event,
        selection,
        activity,
        resolved_gallery,
        event_activities=event_activity,
    )
    index = build_index_or_exit(resolved_gallery, cwd)
    import_plan = plan_imports_or_exit(
        albums,
        index,
        resolved_gallery,
        cwd,
        reimport=reimport,
        force=force,
        normalize_names=normalize_names,
        assignment=assignment,
        compare_imported=not skip_imported,
    )
    print_skipped(
        import_plan.skipped,
        resolved_gallery,
        cwd,
        compared=not skip_imported,
    )

    to_import = [p for p in import_plan.to_import if not is_item_done(str(p.target))]
    if not to_import and not resumed_items():
        typer.echo("Nothing to import.")
        raise typer.Exit(code=0)

    typer.echo(f"Found {len(to_import)} album(s).\n\nImport:")
    result = run_batch_import(
        to_import,
        resolved_gallery,
        resolved_lm,
        dry_run=dry_run,
        analyzer_factory=(
            runtime.face_analyzer_factory
            if resolve_faces_enabled(resolved_gallery)
            else None
        ),
        max_workers=runtime.cpu_count(),
        which=which,
        refresh=runtime.refresh,
        cwd=cwd,
    )
    print_planned_recordings(to_import, resolved_gallery, cwd, dry_run=dry_run)
    # Albums whose derived data is incomplete failed, and are not checked
    # again, but they are in the gallery, which is refreshed with them.
    check_failed = (
        _post_import_check(
            to_import,
            result,
            cwd,
            link_mode=resolved_lm,
            name_rules=resolve_name_rules(resolved_gallery),
            which=which,
        )
        if not dry_run and result.imported
        else []
    )
    placed = _placed_albums(to_import, result)
    warn_unsupported_images([] if dry_run else placed, cwd)
    refreshed = refresh_after_import(
        GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run),
        resolved_gallery,
        placed,
    )

    typer.echo(
        format_dry_run(
            "\n"
            + format_import_all_summary(
                result,
                check_failed,
                len(import_plan.skipped),
                dry_run=dry_run,
            ),
            dry_run=dry_run,
        ),
    )
    if import_all_failed(result, check_failed) or not refreshed:
        raise typer.Exit(code=1)


def _resolve_albums_or_exit(
    base_dir: Path | None,
    album_dirs: list[Path] | None,
    cwd: Path,
) -> list[Path]:
    """Resolve the source albums, reporting skipped non-album directories."""
    albums, non_albums = resolve_import_all_albums(base_dir, album_dirs, cwd=cwd)
    if non_albums:
        typer.echo(
            "\n".join(
                [
                    f"Skipped {len(non_albums)} non-album director(ies):",
                    *(indent(str(relative_path(s, cwd))) for s in non_albums),
                    "",
                ],
            ),
        )
    if not albums:
        typer.echo("No album directories found.")
        raise typer.Exit(code=0)
    return albums


def _placed_albums(
    to_import: list[AlbumPlan],
    result: BatchImportResult,
) -> list[Path]:
    """Return where the albums that are now in the gallery are."""
    placed = set(result.placed)
    return [plan.target for plan in to_import if plan.source in placed]


def _post_import_check(
    to_import: list[AlbumPlan],
    result: BatchImportResult,
    cwd: Path,
    *,
    link_mode: LinkMode,
    name_rules: NameRules,
    which: WhichFn,
) -> list[Path]:
    """Check every album that imported; return those that failed."""
    typer.echo("\nPost-Import Check:")
    imported = set(result.imported)
    check_failed = run_batch_post_import_check(
        [plan.target for plan in to_import if plan.source in imported],
        cwd,
        link_mode=link_mode,
        name_rules=name_rules,
        which=which,
    )
    if check_failed:
        err_console.print(
            "\n".join(
                [
                    "\nTo investigate failures, run:",
                    *(
                        indent(
                            markup_escape(
                                "'photree album check --album-dir "
                                f'"{relative_path(target_dir, cwd)}"\'',
                            ),
                        )
                        for target_dir in check_failed
                    ),
                ],
            ),
        )
    return check_failed
