"""Initialize, refresh and import into every GPS track of a gallery."""

from pathlib import Path

from photree.common.journal import item_done, undone_on_failure
from photree.gps_track.importer import (
    RecordingImportPlan,
    RecordingImportRefusal,
    carry_out_recording_import,
    find_staging_dirs,
    plan_staged_import,
)
from photree.gps_track.recordings import (
    GpsTrackRefresh,
    RefreshStatus,
    init_gps_track,
    plan_gps_track_refresh,
    refresh_gps_track,
)
from photree.gps_track.store.discovery import discover_gps_tracks


def refresh_gps_tracks(
    gallery_dir: Path,
    *,
    dry_run: bool = False,
) -> tuple[GpsTrackRefresh, ...]:
    """Give an ID to each new file of the gallery's GPS tracks."""
    return tuple(
        refresh_gps_track(d, dry_run=dry_run) for d in discover_gps_tracks(gallery_dir)
    )


def init_gps_tracks(gallery_dir: Path, *, dry_run: bool = False) -> tuple[Path, ...]:
    """
    Give an ID to the gallery's GPS tracks that have none, and return those tracks.

    A track whose metadata is unusable is left to the check to report.
    """
    pending = tuple(
        d
        for d in discover_gps_tracks(gallery_dir)
        if plan_gps_track_refresh(d).status is RefreshStatus.NOT_INITIALIZED
    )
    if not dry_run:
        for gps_track_dir in pending:
            with undone_on_failure():
                init_gps_track(gps_track_dir)
            item_done(str(gps_track_dir))
    return pending


def import_staged_recordings(
    gallery_dir: Path,
    *,
    dry_run: bool = False,
) -> tuple[RecordingImportPlan, ...] | RecordingImportRefusal:
    """
    Import what the ``to-import-<source>/`` directories of the gallery's tracks hold.

    Every track is checked before the first is changed: one refusal, holding the
    problems of all of them, stops the batch.
    """
    plans = [
        plan_staged_import(d)
        for d in discover_gps_tracks(gallery_dir)
        if find_staging_dirs(d)
    ]
    problems = tuple(
        problem
        for plan in plans
        if isinstance(plan, RecordingImportRefusal)
        for problem in plan.problems
    )
    if problems:
        return RecordingImportRefusal(problems)
    ready = tuple(p for p in plans if isinstance(p, RecordingImportPlan))
    if not dry_run:
        for plan in ready:
            with undone_on_failure():
                carry_out_recording_import(plan)
            item_done(str(plan.gps_track_dir))
    return ready
