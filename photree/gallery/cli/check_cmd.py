"""The ``photree gallery check`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.batch.batchcli.check import run_batch_check
from photree.album.batch.batchcli.resolution import resolve_gallery_albums
from photree.album.naming import find_lone_series, parse_album_name
from photree.album.output import (
    LONE_SERIES,
    LONE_SERIES_FIX,
    format_naming_issue,
)
from photree.album.store.curated import find_curated_problems
from photree.clihelpers.commands import changes_gallery, logged, reports_command
from photree.clihelpers.console import console, err_console
from photree.clihelpers.options import (
    CHECK_DATE_PART_COLLISION_OPTION,
    CHECK_EXIF_DATE_MATCH_OPTION,
    CHECK_NAMING_OPTION,
    CHECKSUM_OPTION,
    FATAL_EXIF_DATE_MATCH_OPTION,
    FATAL_SIDECAR_OPTION,
    FATAL_WARNINGS_OPTION,
    GALLERY_DIR_OPTION,
)
from photree.clihelpers.progress import run_with_spinner
from photree.clihelpers.resolution import (
    format_gallery_flag,
    resolve_gallery_or_exit,
)
from photree.clihelpers.runtime import runtime_of
from photree.collection.check import build_gallery_lookup, check_all_collections
from photree.collection.output import format_collection_issue
from photree.common.fs import relative_path
from photree.common.output.formatting import (
    CHECK,
    CROSS,
    WARNING,
    indent,
    markup_escape,
)
from photree.common.unicode import nfc
from photree.foundation.gallery_metadata import resolve_name_rules
from photree.foundation.output import format_metadata_problem
from photree.gallery.cli.app import app
from photree.gallery.cli.check_output import format_temp_files
from photree.gallery.faces.check import (
    AlbumFaceDataChanged,
    AlbumFaceDataNotIndexed,
    ClusterIndexOutOfBounds,
    FaceClusterIssue,
    FaceCountMismatch,
    FaceIndexSizeMismatch,
    check_face_clusters,
)
from photree.gallery.folders import find_bad_folder_names
from photree.gallery.leftovers import find_gallery_temp_files
from photree.gallery.names import plan_gallery_names
from photree.gallery.people.check import PeopleIssue, check_people, check_people_groups
from photree.gallery.suggestions.names import suggest_names
from photree.gps_track.check import check_gps_tracks
from photree.gps_track.links import GpsLinkIssue, check_gps_links
from photree.gps_track.output import (
    format_gps_track_result,
    format_gps_track_suggestions,
    format_unfiled_file,
)
from photree.gps_track.store.discovery import discover_gps_tracks, find_unfiled_files


@app.command("check")
@logged(
    "gallery check",
    changes_gallery,
    applies=lambda params: params["refresh_exif_cache"],
)
@reports_command(changes_gallery)
def check_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    checksum: CHECKSUM_OPTION = True,
    fatal_warnings: FATAL_WARNINGS_OPTION = False,
    fatal_sidecar_arg: FATAL_SIDECAR_OPTION = False,
    fatal_exif_date_match: FATAL_EXIF_DATE_MATCH_OPTION = True,
    check_naming: CHECK_NAMING_OPTION = True,
    check_date_part_collision: CHECK_DATE_PART_COLLISION_OPTION = True,
    check_exif_date_match: CHECK_EXIF_DATE_MATCH_OPTION = True,
    refresh_exif_cache: Annotated[
        bool,
        typer.Option(
            "--refresh-exif-cache",
            help="Refresh the EXIF timestamp cache before checking.",
        ),
    ] = False,
) -> None:
    """
    Check all albums, collections and GPS tracks in the gallery.

    Every phase (albums, folder names, what an interrupted write left,
    people, collections, GPS tracks, face clusters) runs even when an earlier one
    fails, so one invocation reports every problem; the exit code is 1 if any
    phase failed.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    albums, display_base = resolve_gallery_albums(resolved)
    albums_ok = run_batch_check(
        albums,
        display_base,
        checksum=checksum,
        fatal_warnings=fatal_warnings,
        fatal_sidecar_arg=fatal_sidecar_arg,
        fatal_exif_date_match=fatal_exif_date_match,
        check_naming=check_naming,
        check_date_part_collision=check_date_part_collision,
        check_exif_date_match=check_exif_date_match,
        refresh_exif_cache=refresh_exif_cache,
        which=runtime.which,
        exit_on_failure=False,
        cwd=cwd,
    )
    results = [
        albums_ok,
        not check_naming or _check_series(albums, cwd, fatal_warnings=fatal_warnings),
        _check_curated(albums, cwd),
        _check_people(resolved, albums, cwd),
        not check_naming or _check_folder_names(resolved, cwd),
        _check_temp_files(resolved, cwd, fatal_warnings=fatal_warnings),
        _check_collections(resolved, cwd),
        _check_gps_tracks(resolved, albums, cwd),
        _check_faces(resolved, cwd),
    ]
    if check_naming:
        _print_name_hints(resolved, albums, cwd)
    if not all(results):
        raise typer.Exit(code=1)


def _print_name_hints(gallery_dir: Path, albums: list[Path], cwd: Path) -> None:
    """Say which command normalizes the names, and which lists the suggestions."""
    flag = format_gallery_flag(gallery_dir, cwd)
    # Accents stored in another form alone are no issue: see check_normalized.
    to_normalize = [
        a for a in plan_gallery_names(gallery_dir) if nfc(a.current_name) != a.new_name
    ]
    suggestions = suggest_names(albums, resolve_name_rules(gallery_dir))
    hints = [
        *(
            [
                (
                    f"{len(to_normalize)} name(s) not normalized. Run 'photree "
                    f"gallery fix --normalize-names --dry-run{flag}' to see the new "
                    "names, then without --dry-run to apply them."
                ),
            ]
            if to_normalize
            else []
        ),
        *(
            [
                (
                    f"{len(suggestions)} name suggestion(s). Run 'photree gallery "
                    f"list-name-suggestions{flag}' to see them."
                ),
            ]
            if suggestions
            else []
        ),
    ]
    if hints:
        typer.echo("\nNames:")
        console.print("\n".join(indent(h) for h in hints), markup=False)


def _check_series(albums: list[Path], cwd: Path, *, fatal_warnings: bool) -> bool:
    """
    Report the albums alone in their series. Returns whether none fails.

    The others may still have to be imported: warnings, which fail the phase only
    under *fatal_warnings*.
    """
    alone = set(
        find_lone_series(
            [
                (a.name, parsed)
                for a in albums
                if (parsed := parse_album_name(a.name)) is not None
            ],
        ),
    )
    if alone:
        mark = CROSS if fatal_warnings else WARNING
        typer.echo("\nSeries:")
        console.print(
            "\n".join(
                f"{mark} {markup_escape(relative_path(a, cwd))}: {LONE_SERIES}"
                for a in albums
                if a.name in alone
            ),
        )
        err_console.print(f"\n{LONE_SERIES_FIX}", markup=False)
    return not (fatal_warnings and alone)


def _check_curated(albums: list[Path], cwd: Path) -> bool:
    """Report the kinds and places that cannot be read. Returns whether all can."""
    problems = [p for album in albums for p in find_curated_problems(album)]
    if problems:
        typer.echo("\nCurated metadata:")
        console.print(
            "\n".join(
                f"{CROSS} {markup_escape(relative_path(p.path, cwd))}: "
                f"{markup_escape(format_metadata_problem(p))}"
                for p in problems
            ),
        )
    return not problems


def _check_people(gallery_dir: Path, albums: list[Path], cwd: Path) -> bool:
    """Check the people, their groups and their albums. Returns whether all passed."""
    issues = (*check_people(gallery_dir, albums), *check_people_groups(gallery_dir))
    if issues:
        typer.echo("\nPeople:")
        console.print(
            "\n".join(
                f"{CROSS} {markup_escape(format_people_issue(i, cwd))}" for i in issues
            ),
        )
    if any(i.error is None for i in issues):
        err_console.print(
            "\nRun 'photree gallery people list"
            f"{format_gallery_flag(gallery_dir, cwd)}' to see the IDs, or 'photree "
            "gallery people add' to add someone.",
            markup=False,
        )
    return not issues


def format_people_issue(issue: PeopleIssue, cwd: Path) -> str:
    """Describe in plain text someone unknown, or a file that cannot be read."""
    path = relative_path(issue.path, cwd)
    return (
        f"{path}: {format_metadata_problem(issue.error)}"
        if issue.error is not None
        else f"{path}: names {issue.person}, whom the gallery does not have"
    )


def _check_folder_names(gallery_dir: Path, cwd: Path) -> bool:
    """Report the folders some filesystems refuse. Returns whether there is none."""
    bad_names = find_bad_folder_names(gallery_dir)
    if bad_names:
        typer.echo("\nFolders:")
        console.print(
            "\n".join(
                line
                for bad in bad_names
                for line in (
                    f"{CROSS} {markup_escape(relative_path(bad.folder, cwd))}",
                    *(
                        indent(markup_escape(format_naming_issue(issue)), 2)
                        for issue in bad.issues
                    ),
                )
            ),
        )
    return not bad_names


def _check_temp_files(gallery_dir: Path, cwd: Path, *, fatal_warnings: bool) -> bool:
    """
    Report the temporary files outside the albums. Returns whether none fails.

    They are safe to delete: warnings, which fail the phase only under
    *fatal_warnings*.
    """
    temp_files = find_gallery_temp_files(gallery_dir)
    if temp_files:
        typer.echo("\nLeft by interrupted runs:")
        console.print(
            format_temp_files(temp_files, cwd, fatal_warnings=fatal_warnings),
        )
    return not (fatal_warnings and temp_files)


def _check_collections(gallery_dir: Path, cwd: Path) -> bool:
    """Run collection checks and print results. Returns whether all passed."""
    col_results = run_with_spinner(
        "Checking collections...",
        # The album checks above already report an album that cannot be read.
        lambda: check_all_collections(
            gallery_dir,
            build_gallery_lookup(gallery_dir),
            resolve_name_rules(gallery_dir),
        ),
    )
    if not col_results:
        return True

    typer.echo("\nCollections:")
    console.print(
        "\n".join(
            line
            for result in col_results
            for icon in [CHECK if result.success else CROSS]
            for line in [
                f"{icon} {markup_escape(relative_path(result.collection_dir, cwd))}",
                *(
                    indent(markup_escape(format_collection_issue(issue)), 2)
                    for issue in result.issues
                ),
            ]
        ),
    )
    failed = [r.collection_dir for r in col_results if not r.success]
    gallery_flag = format_gallery_flag(gallery_dir, cwd)
    if failed:
        err_console.print(
            "\n".join(
                [
                    "\nTo investigate, run:",
                    *(
                        indent(
                            "'photree collection check --dir "
                            f'"{relative_path(d, cwd)}"{gallery_flag}\'',
                        )
                        for d in failed
                    ),
                ],
            ),
            markup=False,
        )
    return not failed


def _check_gps_tracks(gallery_dir: Path, albums: list[Path], cwd: Path) -> bool:
    """Check the GPS tracks and the links to them. Returns whether all passed."""
    results = check_gps_tracks(discover_gps_tracks(gallery_dir))
    unfiled = find_unfiled_files(gallery_dir)
    links = check_gps_links(albums, {i for r in results for i in r.external_ids})
    lines = [
        *(format_gps_track_result(r, cwd) for r in results),
        *(format_unfiled_file(f, cwd) for f in unfiled),
        *(f"{CROSS} {markup_escape(format_gps_link_issue(i, cwd))}" for i in links),
    ]
    if lines:
        typer.echo("\nGPS tracks:")
        console.print("\n".join(lines))
    suggestions = format_gps_track_suggestions(i for r in results for i in r.issues)
    if suggestions:
        err_console.print("\n".join(["", *suggestions]), markup=False)
    return all(r.success for r in results) and not unfiled and not links


def format_gps_link_issue(issue: GpsLinkIssue, cwd: Path) -> str:
    """Describe a broken link to a GPS track in plain text."""
    path = relative_path(issue.path, cwd)
    return (
        f"{path}: {format_metadata_problem(issue.error)}"
        if issue.error is not None
        else f"{path}: links to {issue.link}, which no GPS track has"
    )


def _check_faces(gallery_dir: Path, cwd: Path) -> bool:
    """Validate face cluster consistency. Returns whether it passed."""
    typer.echo("\nFace clusters:")
    result = run_with_spinner(
        "Checking face clusters...",
        lambda: check_face_clusters(gallery_dir),
    )
    if result is None:
        return True
    if result.success:
        console.print(
            f"{CHECK} face clusters "
            f"({result.clusters.face_count} face(s),"
            f" {result.clusters.cluster_count} cluster(s))",
        )
        return True

    console.print(f"{CROSS} face clusters ({len(result.issues)} issue(s))")
    typer.echo("\n".join(indent(format_face_issue(i, cwd), 2) for i in result.issues))
    err_console.print(
        indent(
            "Run 'photree gallery cluster-faces --redetect"
            f"{format_gallery_flag(gallery_dir, cwd)}' to rebuild.",
            2,
        ),
        markup=False,
    )
    return False


def format_face_issue(issue: FaceClusterIssue, cwd: Path) -> str:
    """Describe a face cluster issue in plain text, album paths relative to *cwd*."""
    match issue:
        case ClusterIndexOutOfBounds(cluster_id=cluster_id, count=count):
            return f"cluster {cluster_id}: {count} face index(es) out of bounds"
        case FaceCountMismatch(recorded=recorded, manifest_size=size):
            return (
                f"face count mismatch: clusters.yaml says {recorded}, "
                f"manifest has {size}"
            )
        case FaceIndexSizeMismatch(index_rows=rows, manifest_size=size):
            return (
                f"face index size mismatch: face-index.faiss has {rows} row(s), "
                f"manifest has {size}"
            )
        case AlbumFaceDataNotIndexed(album_dir=album_dir, media_source=ms):
            return (
                f"{relative_path(album_dir, cwd)} ({ms}): "
                "face data not in gallery index"
            )
        case AlbumFaceDataChanged(album_dir=album_dir, media_source=ms):
            return (
                f"{relative_path(album_dir, cwd)} ({ms}): checksum mismatch "
                "(album face data changed)"
            )
