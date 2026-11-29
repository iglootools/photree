"""
Refresh implicit collections and smart collection members.

Called by ``gallery refresh`` to, in order:
1. Scan and validate the albums and collections
2. Sync album titles with collection lifecycle changes
3. Detect album series → create/update/rename/delete implicit collections
4. Materialize smart collection members by date range

Each stage plans its changes first and validates them (target names free,
no two groups claiming one name) before touching the filesystem, so a
refresh that reports a planning error has not half-applied its stage. A
write that fails part-way stops the refresh, which returns it as an error
with the changes written before it. Dry runs follow the same plan, applied
in memory only.

Stages live in their own modules: ``scan`` (phase 1), ``title_sync``
(phase 2), ``series`` / ``implicit_match`` / ``implicit`` (phase 3) and
``smart`` (phase 4); ``result`` holds the result and error types. This
module is the orchestrator.
"""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from photree.collection.id import generate_collection_id
from photree.collection.refresh.implicit import (
    ImplicitChanges,
    refresh_implicit_collections,
)
from photree.collection.refresh.result import CollectionRefreshResult
from photree.collection.refresh.scan import scan_gallery
from photree.collection.refresh.smart import refresh_smart_collections
from photree.collection.refresh.title_sync import TitleSync, sync_album_titles

# Refresh stage names (for progress callbacks)
STAGE_SCAN_ALBUMS = "scan-albums"
STAGE_TITLE_SYNC = "title-sync"
STAGE_IMPLICIT_REFRESH = "implicit-refresh"
STAGE_SMART_REFRESH = "smart-refresh"


@dataclass(frozen=True)
class _Notifier:
    on_stage_start: Callable[[str], None] | None
    on_stage_end: Callable[[str], None] | None

    @contextmanager
    def stage(self, name: str) -> Generator[None]:
        if self.on_stage_start is not None:
            self.on_stage_start(name)
        yield
        if self.on_stage_end is not None:
            self.on_stage_end(name)


def _partial_result(
    implicit: ImplicitChanges,
    sync: TitleSync,
) -> CollectionRefreshResult:
    """Return the result as of the end of the implicit stage."""
    return CollectionRefreshResult(
        created=implicit.created,
        updated=implicit.updated,
        renamed=implicit.renamed,
        deleted=implicit.deleted,
        kept_directories=implicit.kept_directories,
        album_renames=sync.renames,
        errors=implicit.errors,
    )


def refresh_collections(
    gallery_dir: Path,
    *,
    dry_run: bool = False,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
    new_id: Callable[[], str] = generate_collection_id,
) -> CollectionRefreshResult:
    """
    Refresh all collections in the gallery.

    1. Scan and validate album names (light check, no EXIF)
    2. Sync album titles with existing collection lifecycle changes
    3. Refresh implicit collections from album series
    4. Materialize smart collection members

    A stage that fails stops the refresh; a write that fails part-way through
    is returned as a ``FILESYSTEM_ERROR``, with the changes already applied.
    """
    notifier = _Notifier(on_stage_start, on_stage_end)
    with notifier.stage(STAGE_SCAN_ALBUMS):
        scan = scan_gallery(gallery_dir)
    if scan.errors:
        return CollectionRefreshResult(errors=scan.errors)

    with notifier.stage(STAGE_TITLE_SYNC):
        sync = sync_album_titles(scan.albums, scan.collections, dry_run=dry_run)
    if sync.errors:
        return CollectionRefreshResult(album_renames=sync.renames, errors=sync.errors)

    with notifier.stage(STAGE_IMPLICIT_REFRESH):
        implicit = refresh_implicit_collections(
            gallery_dir,
            sync.albums,
            sync.collections,
            dry_run=dry_run,
            new_id=new_id,
        )
    partial = _partial_result(implicit, sync)
    if implicit.errors:
        return partial

    with notifier.stage(STAGE_SMART_REFRESH):
        # The implicit stage's collections, not the disk's: a dry run wrote
        # nothing, yet must see what the implicit stage would create or rename.
        smart = refresh_smart_collections(
            sync.albums,
            implicit.collections,
            dry_run=dry_run,
        )
    return replace(
        partial,
        updated=(*partial.updated, *smart.updated),
        errors=smart.errors,
    )
