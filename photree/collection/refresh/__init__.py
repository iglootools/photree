"""
Refresh the collections of a gallery.

Called by ``gallery refresh`` to, in order:

1. Scan and validate the albums and collections (``scan``)
2. Check the events, name each after its members' dates (``events``), and keep
   one for each album that is in none (``album_events``)
3. Name each era after its periods, and fill it with what starts during them
   (``eras``)
4. Create the directories of the theme categories, and fill each theme with what
   its filter matches (``themes``)

Everything is planned, and its changes validated, before the filesystem is
touched: a refresh that reports a planning error has written nothing. A dry run
plans only (:func:`plan_collection_refresh`, then
:func:`planned_refresh_result`).
"""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from photree.collection.refresh.eras import ErasPlan, plan_eras
from photree.collection.refresh.events import EventsPlan, plan_events
from photree.collection.refresh.moves import CollectionMove, move_collections
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
    CollectionRefreshResult,
)
from photree.collection.refresh.scan import ExistingCollection, scan_gallery
from photree.collection.refresh.themes import (
    create_category_dirs,
    plan_category_dirs,
    plan_themes,
)
from photree.collection.refresh.writes import write_members
from photree.common.batch import run_until_failure
from photree.common.filechanges import delete_path

# Refresh stage names (for progress callbacks)
STAGE_SCAN = "scan"
STAGE_EVENTS = "events"
STAGE_ERAS = "eras"
STAGE_THEMES = "themes"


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
    eras: ErasPlan
    themes: tuple[ExistingCollection, ...]
    """The themes whose matches change, with the metadata to save."""

    category_dirs: tuple[Path, ...]
    """The directories of the theme categories to create."""

    @property
    def moves(self) -> tuple[CollectionMove, ...]:
        """The renames of the events and the eras."""
        return (*self.events.moves, *self.eras.moves)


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
    events = plan_events(gallery_dir, scan.albums, scan.collections)
    if isinstance(events, tuple):
        return CollectionRefreshResult(errors=events)
    eras = plan_eras(scan.albums, events.collections)
    if isinstance(eras, tuple):
        return CollectionRefreshResult(errors=eras)
    themes = plan_themes(gallery_dir, scan.albums, events.collections)
    if isinstance(themes, tuple):
        return CollectionRefreshResult(errors=themes)
    return CollectionRefreshPlan(
        gallery_dir=gallery_dir,
        events=events,
        eras=eras,
        themes=themes.updates,
        category_dirs=plan_category_dirs(gallery_dir),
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
    for stage in (STAGE_EVENTS, STAGE_ERAS, STAGE_THEMES):
        with notifier.stage(stage):
            pass
    return CollectionRefreshResult(
        renamed=tuple((m.path.name, m.target.name) for m in plan.moves),
        updated=tuple(c.name for c in (*plan.eras.updates, *plan.themes)),
        created=tuple(directory.name for directory in plan.category_dirs),
        created_events=tuple(c.name for c in plan.events.created),
        removed_events=tuple(c.name for c in plan.events.removed),
    )


def _write_events(plan: CollectionRefreshPlan) -> CollectionRefreshError | None:
    """Remove, rename, then save the events; return what stopped it, if anything."""
    done, exc = run_until_failure(
        lambda event: delete_path(event.path),
        plan.events.removed,
    )
    if exc is not None:
        return CollectionRefreshError(
            CollectionRefreshErrorKind.EVENT_NOT_REMOVED,
            path=plan.events.removed[done].path,
            cause=exc,
        )
    # The eras are renamed with the events, all or none.
    error = move_collections(plan.gallery_dir, plan.moves)
    return (
        error
        if error is not None
        else write_members((*plan.events.updates, *plan.events.created))[1]
    )


def carry_out_collection_refresh(
    plan: CollectionRefreshPlan,
    *,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
) -> CollectionRefreshResult:
    """
    Write each stage of *plan*.

    The events and eras are renamed all or none: a rename that fails is returned as an
    error, with none made. An event that cannot be removed or saved is returned as
    one too, without the changes made before it. So is an era or a theme that
    cannot be saved, beside those changes. The next refresh completes them.
    """
    notifier = _Notifier(on_stage_start, on_stage_end)
    with notifier.stage(STAGE_EVENTS):
        error = _write_events(plan)
    if error is not None:
        return CollectionRefreshResult(errors=(error,))
    with notifier.stage(STAGE_ERAS):
        written, error = write_members(plan.eras.updates)
    created = 0
    if error is None:
        with notifier.stage(STAGE_THEMES):
            created, error = create_category_dirs(plan.category_dirs)
            if error is None:
                themes_written, error = write_members(plan.themes)
                written += themes_written
    planned = planned_refresh_result(plan)
    return replace(
        planned,
        updated=planned.updated[:written],
        created=planned.created[:created],
        errors=(error,) if error is not None else (),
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
