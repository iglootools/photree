"""
Refresh the collections of a gallery.

Called by ``gallery refresh`` to, in order:

1. Scan and validate the albums and collections (``scan``)
2. Check the events, and name each after its members' dates (``events``)

Everything is planned, and its changes validated, before the filesystem is
touched: a refresh that reports a planning error has written nothing. A dry run
plans only (:func:`plan_collection_refresh`, then
:func:`planned_refresh_result`).
"""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from photree.collection.refresh.events import EventsPlan, plan_events
from photree.collection.refresh.moves import move_events
from photree.collection.refresh.result import CollectionRefreshResult
from photree.collection.refresh.scan import scan_gallery

# Refresh stage names (for progress callbacks)
STAGE_SCAN = "scan"
STAGE_EVENTS = "events"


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
    events: EventsPlan


def plan_collection_refresh(
    gallery_dir: Path,
    *,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
) -> CollectionRefreshPlan | CollectionRefreshResult:
    """
    Plan a refresh of all collections in the gallery, writing nothing.

    Returns the refusal instead, as a result holding the errors, when a stage
    cannot be planned. The scan runs as the ``scan`` stage.
    """
    with _Notifier(on_stage_start, on_stage_end).stage(STAGE_SCAN):
        scan = scan_gallery(gallery_dir)
    if scan.errors:
        return CollectionRefreshResult(errors=scan.errors)
    match plan_events(gallery_dir, scan.albums, scan.collections):
        case tuple() as errors:
            return CollectionRefreshResult(errors=errors)
        case events:
            return CollectionRefreshPlan(gallery_dir=gallery_dir, events=events)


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
    with _Notifier(on_stage_start, on_stage_end).stage(STAGE_EVENTS):
        pass
    return CollectionRefreshResult(
        renamed=tuple((m.path.name, m.target.name) for m in plan.events.moves),
    )


def carry_out_collection_refresh(
    plan: CollectionRefreshPlan,
    *,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
) -> CollectionRefreshResult:
    """
    Write each stage of *plan*.

    The events are renamed all or none: a rename that fails is returned as an
    error, with none made.
    """
    with _Notifier(on_stage_start, on_stage_end).stage(STAGE_EVENTS):
        error = move_events(plan.gallery_dir, plan.events.moves)
    return (
        CollectionRefreshResult(errors=(error,))
        if error is not None
        else planned_refresh_result(plan)
    )


def refresh_collections(
    gallery_dir: Path,
    *,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
) -> CollectionRefreshResult:
    """
    Refresh all collections in the gallery: plan the refresh, then carry it out.

    A refresh that cannot be planned writes nothing, and returns the errors.
    """
    match plan_collection_refresh(
        gallery_dir,
        on_stage_start=on_stage_start,
        on_stage_end=on_stage_end,
    ):
        case CollectionRefreshPlan() as plan:
            return carry_out_collection_refresh(
                plan,
                on_stage_start=on_stage_start,
                on_stage_end=on_stage_end,
            )
        case refused:
            return refused
