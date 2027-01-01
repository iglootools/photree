"""The ``photree gallery list-regions`` command."""

from pathlib import Path

import typer

from photree.album.derived.bounds import load_album_boxes
from photree.album.store.album_discovery import discover_gallery_albums
from photree.clihelpers.console import err_console
from photree.clihelpers.options import (
    GALLERY_DIR_OPTION,
    OUTPUT_FILE_OPTION,
    OUTPUT_FORMAT_OPTION,
    OutputFormat,
)
from photree.clihelpers.progress import run_with_spinner
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sink import write_csv, write_text
from photree.collection.themes.query.conditions import is_in_regions
from photree.collection.themes.regions import (
    Region,
    compute_region_shares,
    load_regions,
    regions_path,
)
from photree.common.fs import relative_path
from photree.foundation.ids import RegionId
from photree.gallery.cli.app import app

_CSV_HEADER = ("id", "title", "albums")


@app.command("list-regions")
def list_regions_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """
    List the regions a theme can look for, with how many albums are in each.

    They are the features of the gallery's .photree/curated/regions.geojson.
    """
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    regions = load_regions(resolved)
    counts = run_with_spinner(
        "Locating the albums...",
        lambda: _count_albums(resolved, regions),
    )
    match output_format:
        case OutputFormat.CSV:
            write_csv(
                _CSV_HEADER,
                ([r.id, r.title, str(counts[r.id])] for r in regions.values()),
                output_file,
            )
        case OutputFormat.HUMAN if not regions:
            write_text(["No regions."], output_file)
            err_console.print(
                f"\nAdd them to {relative_path(regions_path(resolved), cwd)}, as "
                "polygons that have an id and a title.",
                markup=False,
            )
        case OutputFormat.HUMAN:
            write_text(
                [
                    f"{r.id}  {r.title}  ({counts[r.id]} album(s))"
                    for r in regions.values()
                ],
                output_file,
            )


def _count_albums(
    gallery_dir: Path,
    regions: dict[RegionId, Region],
) -> dict[RegionId, int]:
    located = [
        compute_region_shares(load_album_boxes(album), regions.values())
        for album in (discover_gallery_albums(gallery_dir) if regions else ())
    ]
    return {
        region_id: sum(is_in_regions(shares, [region_id]) for shares in located)
        for region_id in regions
    }
