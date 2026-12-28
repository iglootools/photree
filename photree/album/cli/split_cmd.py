"""The ``photree album split`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.cli.app import app
from photree.album.cli.runtime import album_runtime_of
from photree.album.regroup.output import (
    format_nothing_to_split,
    format_regroup_error,
    format_split,
    format_split_warnings,
    format_updated_collections,
)
from photree.album.regroup.rules import RegroupError
from photree.album.regroup.split import (
    DEFAULT_MAX_MEDIA,
    AlbumSplitPlan,
    carry_out_album_split,
    plan_album_split,
)
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE, MediaSourceName
from photree.clihelpers.commands import changes_regrouped, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import (
    AlbumState,
    GalleryRefresh,
    managed_gallery_of,
)
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import CollectionsUpdate, Runtime
from photree.clihelpers.sysdeps import EXIF_DEPS
from photree.clihelpers.usage import mutually_exclusive_error
from photree.common.output.formatting import (
    WARNING,
    format_dry_run,
    format_flags,
    markup_escape,
)
from photree.foundation.gallery_metadata import find_gallery_dir


@app.command("split")
@logged("album split", changes_regrouped("album_dir"))
def split_cmd(
    ctx: typer.Context,
    album_dir: Annotated[
        Path,
        typer.Option(
            "--album-dir",
            "-a",
            help="Album directory.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = Path(),
    *,
    max_media: Annotated[
        int,
        typer.Option(
            "--max-media",
            min=1,
            help=(
                "Most photos and videos an album may hold. The default is what "
                "Facebook accepts in one album."
            ),
        ),
    ] = DEFAULT_MAX_MEDIA,
    media_source: Annotated[
        str | None,
        typer.Option(
            "--media-source",
            help=(
                "Media source whose photos and videos are counted, and whose "
                "capture times decide where to split."
            ),
            show_default=DEFAULT_MEDIA_SOURCE,
        ),
    ] = None,
    all_media_sources: Annotated[
        bool,
        typer.Option(
            "--all-media-sources",
            help="Count every media source together, instead of one.",
        ),
    ] = False,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Split an album into several, each holding at most a number of media.

    An album of one day is split by capture time into numbered parts (01, 02,
    ...). A longer one is split between days only, and each new album is dated by
    the days it holds. The media sources that are not counted follow the time
    ranges of the one that is.

    The first album keeps the ID, and media keep theirs. In a gallery, the
    manual collections listing the album list the new ones too.

    The new albums are then refreshed, in a gallery or not, unless
    --no-gallery-refresh is given.
    """
    if all_media_sources and media_source is not None:
        raise mutually_exclusive_error(
            ["--media-source", "--all-media-sources"],
            command="album split",
        )
    runtime = album_runtime_of(ctx)
    cwd = runtime.cwd()
    album_dir = album_dir.resolve()
    galleries = GalleryRefresh.prepare(
        runtime,
        [album_dir],
        enabled=gallery_refresh,
        dry_run=dry_run,
        leaves=AlbumState.STALE,
        outside_gallery=True,
        deps=EXIF_DEPS,
    )
    gallery_dir = managed_gallery_of(album_dir)
    try:
        plan = plan_album_split(
            album_dir,
            gallery_dir=gallery_dir,
            max_media=max_media,
            media_source=(
                None
                if all_media_sources
                else MediaSourceName(media_source or DEFAULT_MEDIA_SOURCE)
            ),
            read_timestamps=runtime.read_timestamps,
        )
    except RegroupError as exc:
        err_console.print(format_regroup_error(exc, cwd), markup=False)
        raise typer.Exit(code=1) from exc
    if not plan.parts:
        typer.echo(format_nothing_to_split(plan, max_media, cwd))
        return

    collections = _plan_collections(runtime, plan, gallery_dir)
    if not dry_run:
        carry_out_album_split(
            plan,
            staging_root=find_gallery_dir(album_dir) or album_dir.parent,
        )
        collections.carry_out()
    typer.echo(
        format_dry_run(format_split(plan, cwd, dry_run=dry_run), dry_run=dry_run),
    )
    if collections.collections:
        typer.echo(
            format_dry_run(
                format_updated_collections(
                    collections.collections,
                    cwd,
                    dry_run=dry_run,
                ),
                dry_run=dry_run,
            ),
        )
    flags = format_flags(
        [
            (f"--max-media {max_media}", max_media != DEFAULT_MAX_MEDIA),
            (f'--media-source "{media_source}"', media_source is not None),
            ("--all-media-sources", all_media_sources),
        ],
    )
    for warning in format_split_warnings(plan, max_media, cwd, extra_flags=flags):
        err_console.print(f"{WARNING} {markup_escape(warning)}")
    galleries.finish([album_dir] if dry_run else [p.album_dir for p in plan.parts])


def _plan_collections(
    runtime: Runtime,
    plan: AlbumSplitPlan,
    gallery_dir: Path | None,
) -> CollectionsUpdate:
    return (
        runtime.plan_collections_update(
            gallery_dir,
            {plan.album_id: tuple(part.album_id for part in plan.parts)},
        )
        if gallery_dir is not None
        else CollectionsUpdate()
    )
