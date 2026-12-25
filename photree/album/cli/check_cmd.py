"""The ``photree album check`` command."""

from contextlib import nullcontext
from pathlib import Path
from typing import Annotated

import typer

from photree.album import check as album_check, naming as album_naming
from photree.album.check.output import (
    album as album_output,
    troubleshoot as troubleshoot_output,
)
from photree.album.cli.app import app
from photree.album.cli.media_source_conflict import format_media_source_conflict
from photree.album.exif_cache.refresh import (
    refresh_exif_cache as refresh_album_exif_cache,
)
from photree.album.formats import IMG_EXTENSIONS, VID_EXTENSIONS
from photree.album.store.album_discovery import discover_albums
from photree.album.store.media_sources_discovery import (
    MediaSourceConflictError,
    discover_media_sources,
    find_media_source_conflicts,
)
from photree.clihelpers.commands import changes_param, logged, reports_command
from photree.clihelpers.console import console, err_console
from photree.clihelpers.options import (
    CHECK_DATE_PART_COLLISION_OPTION,
    CHECK_EXIF_DATE_MATCH_OPTION,
    CHECK_NAMING_OPTION,
    CHECKSUM_OPTION,
    FATAL_EXIF_DATE_MATCH_OPTION,
    FATAL_SIDECAR_OPTION,
    FATAL_WARNINGS_OPTION,
)
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.progress import SilentProgressBar
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sysdeps import CHECK_DEPS, EXIF_DEPS, require_system_deps
from photree.common.exif import exiftool_session
from photree.common.fs import count_unique_media_numbers, relative_path
from photree.common.sysdeps import WhichFn
from photree.foundation.gallery_metadata import resolve_link_mode, resolve_name_rules


@app.command("check")
@logged(
    "album check",
    changes_param("album_dir"),
    applies=lambda params: params["refresh_exif_cache"],
)
@reports_command(changes_param("album_dir"))
def check_cmd(
    ctx: typer.Context,
    album_dir: Annotated[
        Path,
        typer.Option(
            "--album-dir",
            "-a",
            help="Album directory to check.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = Path(),
    *,
    checksum: CHECKSUM_OPTION = True,
    fatal_warnings: FATAL_WARNINGS_OPTION = False,
    fatal_sidecar_arg: FATAL_SIDECAR_OPTION = False,
    fatal_exif_date_match: FATAL_EXIF_DATE_MATCH_OPTION = True,
    check_naming: CHECK_NAMING_OPTION = True,
    check_exif_date_match: CHECK_EXIF_DATE_MATCH_OPTION = True,
    check_date_part_collision: CHECK_DATE_PART_COLLISION_OPTION = True,
    refresh_exif_cache: Annotated[
        bool,
        typer.Option(
            "--refresh-exif-cache",
            help="Refresh the EXIF timestamp cache before checking.",
        ),
    ] = False,
) -> None:
    """Check system prerequisites, album directory structure, and file integrity."""
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    which = runtime.which
    # The same gate as albums and gallery check: a missing binary is a property
    # of the machine, reported once before any work rather than as a failed
    # check. --refresh-exif-cache cannot degrade without exiftool.
    require_system_deps(
        (*CHECK_DEPS, *EXIF_DEPS) if refresh_exif_cache else CHECK_DEPS,
        which=which,
    )
    _require_no_media_source_conflict(album_dir, cwd)
    if refresh_exif_cache:
        refresh_album_exif_cache(album_dir, which=which)

    result = _run_check(
        album_dir,
        checksum=checksum,
        check_naming=check_naming,
        check_exif_date_match=check_exif_date_match,
        print_exiftool_status=not refresh_exif_cache,
        which=which,
    )
    typer.echo("")

    fatal_sidecar = fatal_warnings or fatal_sidecar_arg
    fatal_exif = fatal_warnings or fatal_exif_date_match
    fatal_leftovers = fatal_warnings
    album_dir_display = str(relative_path(album_dir, cwd))

    console.print(
        album_output.format_album_preflight_checks(
            result,
            fatal_sidecar=fatal_sidecar,
            fatal_exif=fatal_exif,
            fatal_leftovers=fatal_leftovers,
            album_dir=album_dir_display,
        ),
    )
    # Evaluated before the failure test (not short-circuited by it) so the
    # collision report is printed even when the album check already failed.
    collisions_ok = not (check_naming and check_date_part_collision) or (
        _check_sibling_date_collisions(album_dir)
    )
    if (
        not result.success
        or result.has_fatal_warnings(
            fatal_sidecar=fatal_sidecar,
            fatal_exif=fatal_exif,
            fatal_leftovers=fatal_leftovers,
        )
        or not collisions_ok
    ):
        _print_troubleshooting(
            result,
            album_dir_display=album_dir_display,
            fatal_sidecar=fatal_sidecar,
            fatal_exif=fatal_exif,
            fatal_leftovers=fatal_leftovers,
        )
        raise typer.Exit(code=1)


def _require_no_media_source_conflict(album_dir: Path, cwd: Path) -> None:
    """Report an iOS/std media source name clash, which no other check survives."""
    conflicts = find_media_source_conflicts(album_dir)
    if conflicts:
        err_console.print(
            format_media_source_conflict(
                MediaSourceConflictError(album_dir, conflicts),
                cwd,
            ),
            markup=False,
        )
        raise typer.Exit(code=1)


def _count_media_items(album_dir: Path) -> int:
    """Count unique media numbers across all media sources' orig dirs."""
    return sum(
        count_unique_media_numbers(album_dir / c.orig_img_dir, IMG_EXTENSIONS)
        + count_unique_media_numbers(album_dir / c.orig_vid_dir, VID_EXTENSIONS)
        for c in discover_media_sources(album_dir)
    )


def _run_check(
    album_dir: Path,
    *,
    checksum: bool,
    check_naming: bool,
    check_exif_date_match: bool,
    print_exiftool_status: bool,
    which: WhichFn,
) -> album_check.AlbumPreflightResult:
    """
    Run every check on the album, with a progress bar over its media items.

    With *print_exiftool_status*, print whether exiftool was found, under the
    gate's system checks (the gate printed it already when it required it).
    """
    file_count = _count_media_items(album_dir)
    progress_cm = (
        SilentProgressBar(total=file_count, description="Checking")
        if file_count > 0
        else nullcontext(None)
    )
    with (
        exiftool_session(enabled=check_exif_date_match, which=which) as exiftool,
        progress_cm as progress,
    ):
        if print_exiftool_status:
            console.print(
                album_output.exiftool_check(
                    enabled=check_exif_date_match,
                    available=exiftool is not None,
                ),
            )
        return album_check.run_album_check(
            album_dir,
            exiftool=exiftool,
            link_mode=resolve_link_mode(None, album_dir),
            checksum=checksum,
            check_naming_flag=check_naming,
            name_rules=resolve_name_rules(album_dir),
            on_file_checked=progress.advance if progress is not None else None,
        )


def _check_sibling_date_collisions(album_dir: Path) -> bool:
    """Print date collisions against sibling albums; return whether there are none."""
    parsed_siblings = [
        (a.name, parsed)
        for a in discover_albums(album_dir.parent)
        if (parsed := album_naming.parse_album_name(a.name)) is not None
    ]
    batch_naming = album_naming.check_batch_date_collisions(parsed_siblings)
    console.print(album_output.format_batch_naming_issues(batch_naming))
    return batch_naming.success


def _print_troubleshooting(
    result: album_check.AlbumPreflightResult,
    *,
    album_dir_display: str,
    fatal_sidecar: bool,
    fatal_exif: bool,
    fatal_leftovers: bool,
) -> None:
    troubleshoot = troubleshoot_output.format_album_preflight_troubleshoot(
        result,
        album_dir=album_dir_display,
    )
    if troubleshoot is not None:
        typer.echo("")
        err_console.print(troubleshoot)
    if result.success and result.has_fatal_warnings(
        fatal_sidecar=fatal_sidecar,
        fatal_exif=fatal_exif,
        fatal_leftovers=fatal_leftovers,
    ):
        typer.echo("")
        err_console.print(
            album_output.format_fatal_warnings(
                result,
                fatal_sidecar=fatal_sidecar,
                fatal_exif=fatal_exif,
                fatal_leftovers=fatal_leftovers,
            ),
        )
