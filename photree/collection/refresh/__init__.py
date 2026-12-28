"""
Refresh implicit collections and smart collection members.

Called by ``gallery refresh`` to, in order:
1. Scan and validate the albums and collections
2. Sync album titles with collection lifecycle changes
3. Detect album series → create/update/rename/delete implicit collections
4. Materialize smart collection members by date range

Every stage is planned, and its changes validated (target names free, no
two groups claiming one name), before the filesystem is touched, each stage
planned from what the earlier ones leave: a refresh that reports a planning
error has written nothing. A write that fails part-way stops the refresh,
which returns it as an error with the changes written before it. A dry run
plans only (:func:`plan_collection_refresh`, then
:func:`planned_refresh_result`).

Stages live in their own modules: ``scan`` (phase 1), ``title_sync``
(phase 2), ``series`` / ``implicit_match`` / ``implicit`` (phase 3) and
``smart`` (phase 4); ``result`` holds the result and error types. This
module is the orchestrator.
"""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from photree.collection.id import generate_collection_id
from photree.collection.refresh.implicit import (
    ImplicitChanges,
    ImplicitPlan,
    carry_out_implicit_collections,
    plan_implicit_collections,
    planned_implicit_changes,
)
from photree.collection.refresh.result import CollectionRefreshResult
from photree.collection.refresh.scan import scan_gallery
from photree.collection.refresh.smart import (
    SmartChanges,
    SmartPlan,
    carry_out_smart_collections,
    plan_smart_collections,
)
from photree.collection.refresh.title_sync import (
    TitleSync,
    TitleSyncPlan,
    carry_out_title_sync,
    plan_title_sync,
    planned_title_sync,
)
from photree.foundation.ids import CollectionId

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


@dataclass(frozen=True)
class CollectionRefreshPlan:
    """What each stage of a collection refresh does, decided before any writes."""

    gallery_dir: Path
    title_sync: TitleSyncPlan
    implicit: ImplicitPlan
    smart: SmartPlan


def plan_collection_refresh(
    gallery_dir: Path,
    *,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
    new_id: Callable[[], CollectionId] = generate_collection_id,
) -> CollectionRefreshPlan | CollectionRefreshResult:
    """
    Plan a refresh of all collections in the gallery, writing nothing.

    1. Scan and validate album names (light check, no EXIF)
    2. Plan the album title sync with collection lifecycle changes
    3. Plan the implicit collections from album series, as the sync leaves them
    4. Plan the smart collection members, as the implicit stage leaves them

    Returns the refusal instead, as a result holding the errors, when a stage
    cannot be planned. The scan runs as the ``scan-albums`` stage.
    """
    with _Notifier(on_stage_start, on_stage_end).stage(STAGE_SCAN_ALBUMS):
        scan = scan_gallery(gallery_dir)
    if scan.errors:
        return CollectionRefreshResult(errors=scan.errors)
    match plan_title_sync(scan.albums, scan.collections):
        case tuple() as errors:
            return CollectionRefreshResult(errors=errors)
        case title_sync:
            pass
    synced = planned_title_sync(title_sync)
    match plan_implicit_collections(
        gallery_dir,
        synced.albums,
        synced.collections,
        new_id=new_id,
    ):
        case tuple() as errors:
            return CollectionRefreshResult(errors=errors)
        case implicit:
            pass
    return CollectionRefreshPlan(
        gallery_dir=gallery_dir,
        title_sync=title_sync,
        implicit=implicit,
        smart=plan_smart_collections(
            synced.albums,
            planned_implicit_changes(implicit).collections,
        ),
    )


def _result(
    sync: TitleSync,
    implicit: ImplicitChanges | None = None,
    smart: SmartChanges | None = None,
) -> CollectionRefreshResult:
    """Return the result of the stages that ran, the last one's errors included."""
    implicit = implicit or ImplicitChanges()
    smart = smart or SmartChanges()
    return CollectionRefreshResult(
        created=implicit.created,
        updated=(*implicit.updated, *smart.updated),
        renamed=implicit.renamed,
        deleted=implicit.deleted,
        kept_directories=implicit.kept_directories,
        album_renames=sync.renames,
        errors=(*sync.errors, *implicit.errors, *smart.errors),
    )


def planned_refresh_result(
    plan: CollectionRefreshPlan,
    *,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
) -> CollectionRefreshResult:
    """
    Return what carrying out *plan* reports, without carrying it out.

    Goes through the same stages as :func:`carry_out_collection_refresh`, so a
    dry run's progress reads as the real run's.
    """
    notifier = _Notifier(on_stage_start, on_stage_end)
    for stage in (STAGE_TITLE_SYNC, STAGE_IMPLICIT_REFRESH, STAGE_SMART_REFRESH):
        with notifier.stage(stage):
            pass
    return _result(
        planned_title_sync(plan.title_sync),
        planned_implicit_changes(plan.implicit),
        plan.smart.result(),
    )


def carry_out_collection_refresh(
    plan: CollectionRefreshPlan,
    *,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
) -> CollectionRefreshResult:
    """
    Write each stage of *plan* in turn: title sync, implicit, then smart.

    A write that fails stops the refresh, and is returned as a
    ``FILESYSTEM_ERROR`` with the changes already applied; the later stages
    do not run.
    """
    notifier = _Notifier(on_stage_start, on_stage_end)
    with notifier.stage(STAGE_TITLE_SYNC):
        sync = carry_out_title_sync(plan.title_sync)
    if sync.errors:
        return _result(sync)
    with notifier.stage(STAGE_IMPLICIT_REFRESH):
        implicit = carry_out_implicit_collections(plan.gallery_dir, plan.implicit)
    if implicit.errors:
        return _result(sync, implicit)
    with notifier.stage(STAGE_SMART_REFRESH):
        smart = carry_out_smart_collections(plan.smart)
    return _result(sync, implicit, smart)


def refresh_collections(
    gallery_dir: Path,
    *,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
    new_id: Callable[[], CollectionId] = generate_collection_id,
) -> CollectionRefreshResult:
    """
    Refresh all collections in the gallery: plan the refresh, then carry it out.

    A refresh that cannot be planned writes nothing, and returns the errors.
    """
    match plan_collection_refresh(
        gallery_dir,
        on_stage_start=on_stage_start,
        on_stage_end=on_stage_end,
        new_id=new_id,
    ):
        case CollectionRefreshPlan() as plan:
            return carry_out_collection_refresh(
                plan,
                on_stage_start=on_stage_start,
                on_stage_end=on_stage_end,
            )
        case refused:
            return refused
