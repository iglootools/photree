"""
Import existing album directories into a gallery.

Copies an album directory into the gallery's ``albums/YYYY/`` structure,
then ensures it has an ID, up-to-date JPEGs, optimized links, and passes
integrity checks.

Both a first import and a reimport build the new copy in the gallery's staging
area (``.photree/staging/``, which album discovery never enters) and only move
it into place once every stage has succeeded. A failure therefore never leaves
a half-built album at the target name, where the next run would mistake it for
an imported one.
"""

import shutil
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from photree.album.faces.detect import FaceAnalyzerFactory
from photree.album.faces.failures import FaceFailure
from photree.album.id import generate_album_id
from photree.album.jpeg import ConvertFile, JpegConversionFailure
from photree.album.refresh import (
    AlbumRefreshResult,
    RefreshFn,
    refresh_album_derived_data,
)
from photree.album.store.hidden_names import (
    gallery_album_dir,
    import_staging_dir,
    reimport_backup_dir,
    reimport_staging_dir,
)
from photree.album.store.media_metadata import load_media_metadata, save_media_metadata
from photree.album.store.metadata import load_album_metadata, save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.common.exif import ExifTagReader
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.linking import LinkMode
from photree.foundation.staging import (
    StagingKind,
    prune_staging_dir,
)

STAGE_COPY = "copy"
STAGE_ID = "id"
STAGE_REFRESH_DERIVED = "refresh-derived"

type JpegFailures = tuple[tuple[str, JpegConversionFailure], ...]
type FaceFailures = tuple[tuple[str, FaceFailure], ...]


class TargetExistsError(ValueError):
    """
    The gallery already has a directory at the import target.

    Carries the path as data so the CLI can render it with ``relative_path``.
    """

    def __init__(self, target: Path) -> None:
        """Build the error from the import target that already exists."""
        self.target = target
        super().__init__(f"Target already exists: {target}")


@dataclass(frozen=True)
class LeftoverBackup:
    """
    The old copy a reimport moved aside, then could not delete.

    The new copy is in place at *target_dir*; *path* is a stale duplicate of
    it, which the next import refuses to run past (see
    :func:`~photree.album.store.hidden_names.find_reimport_backups`) until it is
    deleted. *error* is why the deletion failed.
    """

    path: Path
    target_dir: Path
    error: OSError


@dataclass(frozen=True)
class AlbumImportResult:
    """
    The outcome of one album's import: where it went and what derived data failed.

    *leftover_backup* is set when a reimport placed the new copy but could not
    delete the old one.
    """

    album_name: str
    target_dir: Path
    id_generated: bool
    jpeg_failures: JpegFailures = ()
    face_failures: FaceFailures = ()
    leftover_backup: LeftoverBackup | None = None

    @property
    def complete(self) -> bool:
        """Whether derived data was fully rebuilt (no JPEG or face failures)."""
        return not self.jpeg_failures and not self.face_failures


def _notify(callback: Callable[[str], None] | None, stage: str) -> None:
    if callback is not None:
        callback(stage)


def compute_target_dir(gallery_dir: Path, album_name: str) -> Path:
    """Compute the target path: ``<gallery_dir>/albums/YYYY/<album_name>``."""
    return gallery_album_dir(gallery_dir, album_name)


@dataclass(frozen=True)
class ImportPipeline:
    """
    Everything the copy → ID → refresh stages need besides the paths.

    One value shared by a first import and a reimport, so a new option or seam
    is added in one place. The defaults are the real implementations; *refresh*
    and *new_id* are seams tests replace.
    """

    link_mode: LinkMode = LinkMode.HARDLINK
    max_workers: int | None = None
    convert_file: ConvertFile | None = None
    exiftool: ExifTagReader | None = None
    analyzer_factory: FaceAnalyzerFactory | None = None
    refresh: RefreshFn = refresh_album_derived_data
    new_id: Callable[[], str] = generate_album_id
    on_stage_start: Callable[[str], None] | None = None
    on_stage_end: Callable[[str], None] | None = None

    def stage(self, name: str) -> _StageScope:
        """Return a scope that notifies the start and successful end of *name*."""
        return _StageScope(self, name)

    def generate_id(self, work_dir: Path, steps: AlbumImportSteps) -> None:
        """Give the staged copy an album ID, when *steps* says it has none."""
        with self.stage(STAGE_ID):
            if steps.generate_id:
                save_album_metadata(work_dir, AlbumMetadata(id=self.new_id()))

    def refresh_derived(self, work_dir: Path) -> AlbumRefreshResult:
        """
        Rebuild derived data (browsable, JPEG, media IDs, EXIF, faces).

        Returns the refresh result, carrying the per-file JPEG conversion and
        face detection failures the refresh survived.
        """
        with self.stage(STAGE_REFRESH_DERIVED):
            return self.refresh(
                work_dir,
                link_mode=self.link_mode,
                max_workers=self.max_workers,
                convert_file=self.convert_file,
                exiftool=self.exiftool,
                analyzer_factory=self.analyzer_factory,
            )

    def build(self, steps: AlbumImportSteps, staging: Path) -> AlbumRefreshResult:
        """
        Copy the source of *steps* to *staging* and bring it to a finished state.

        For a reimport, the existing album's ID and media-id UUIDs replace the
        source's own metadata before the refresh.
        """
        with self.stage(STAGE_COPY):
            if staging.exists():
                shutil.rmtree(staging)
            staging.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(str(steps.source_dir), str(staging))
            if steps.existing_dir is not None:
                _restore_photree(steps.existing_dir, staging)
        self.generate_id(staging, steps)
        return self.refresh_derived(staging)


def planned_import_result(steps: AlbumImportSteps) -> AlbumImportResult:
    """
    Return the result *steps* leads to, before any of them runs.

    What a dry run reports: where the album goes and whether it gets an ID,
    with no derived data refreshed, so no failure yet.
    """
    return AlbumImportResult(
        album_name=steps.source_dir.name,
        target_dir=steps.target_dir,
        id_generated=steps.generate_id,
    )


def _import_result(
    steps: AlbumImportSteps,
    refreshed: AlbumRefreshResult,
) -> AlbumImportResult:
    return replace(
        planned_import_result(steps),
        jpeg_failures=refreshed.jpeg_failures,
        face_failures=refreshed.face_failures,
    )


@dataclass(frozen=True)
class _StageScope:
    """Context manager notifying stage start and (successful) end."""

    pipeline: ImportPipeline
    name: str

    def __enter__(self) -> None:
        _notify(self.pipeline.on_stage_start, self.name)

    def __exit__(self, exc_type: object, *_: object) -> None:
        if exc_type is None:
            _notify(self.pipeline.on_stage_end, self.name)


@contextmanager
def _removed_on_failure(
    gallery_dir: Path,
    kind: StagingKind,
    staging: Path,
) -> Generator[None]:
    """
    Delete *staging* if the block raises, then re-raise.

    Either way, the staging directories the block leaves empty are removed.
    """
    try:
        yield
    except BaseException:
        # Best-effort cleanup: a second failure here must not mask the first.
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        prune_staging_dir(gallery_dir, kind)
        prune_staging_dir(gallery_dir, StagingKind.REPLACED)


def _restore_photree(metadata_src: Path, dst: Path) -> None:
    """
    Replace ``dst/.photree`` with metadata preserved from *metadata_src*.

    Keeps only the album ID (``album.yaml``) and media-id UUIDs
    (``media-ids/``) from the existing gallery copy; the source's own
    (usually ID-less) metadata and any derived ``cache/`` are discarded so
    the refresh stage rebuilds derived data cleanly.

    An existing copy without an ``album.yaml`` is not the source's album, so
    the source's own ID and UUIDs are kept instead: dropping them would give
    the album a new ID and orphan every reference to it.
    """
    photree_dir = dst / PHOTREE_DIR
    keep_from = metadata_src if load_album_metadata(metadata_src) is not None else dst
    meta = load_album_metadata(keep_from)
    media_meta = load_media_metadata(keep_from)
    if photree_dir.exists():
        shutil.rmtree(photree_dir)
    if meta is not None:
        save_album_metadata(dst, meta)
    if media_meta is not None:
        save_media_metadata(dst, media_meta)


def swap_into_place(
    gallery_dir: Path,
    existing_dir: Path,
    staging: Path,
    target_dir: Path,
) -> LeftoverBackup | None:
    """
    Replace the gallery album with the staged rebuild.

    Moves the live album aside, moves *staging* into *target_dir* (which may
    differ from *existing_dir* on a rename), then removes the old copy. Two
    renames keep the window where neither copy exists as small as possible.
    If the second rename fails, the live album is moved back before the error
    propagates, so a failed swap never loses the gallery copy.

    The aside copy goes to the gallery's ``.photree/staging/replaced/``, under
    *existing_dir*'s name, so a process that dies between the renames leaves a
    copy whose name says where it belongs (see
    :func:`~photree.album.store.hidden_names.find_reimport_backups`).
    With ``albums/`` on another filesystem, that first rename fails, and
    nothing has moved.

    Returns the old copy when deleting it fails, ``None`` otherwise: the swap
    has succeeded by then, so raising would report the new copy as not placed.
    """
    backup = reimport_backup_dir(gallery_dir, existing_dir)
    if backup.exists():
        shutil.rmtree(backup)
    backup.parent.mkdir(parents=True, exist_ok=True)
    existing_dir.rename(backup)
    try:
        target_dir.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(target_dir)
    except BaseException:
        backup.rename(existing_dir)
        raise
    try:
        _remove_aside_copy(backup)
    except OSError as exc:
        return LeftoverBackup(path=backup, target_dir=target_dir, error=exc)
    return None


def _remove_aside_copy(backup: Path) -> None:
    """
    Delete the copy a reimport moved aside, its ``.photree/`` last.

    A deletion that fails partway then leaves a copy that still has its album
    ID, by which the next import tells it for a stale duplicate of the live
    album (see
    :func:`~photree.album.store.hidden_names.find_reimport_backups`). With the
    ID deleted first, it would read as an album the swap left hidden, to be
    renamed back.
    """
    photree_dir = backup / PHOTREE_DIR
    for entry in [e for e in backup.iterdir() if e != photree_dir]:
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    shutil.rmtree(backup)


_DEFAULT_PIPELINE = ImportPipeline()


@dataclass(frozen=True)
class AlbumImportSteps:
    """
    What importing one album does, decided before anything is copied.

    The source is copied to the gallery's staging area, given an album ID
    when *generate_id*, refreshed, then moved to *target_dir*. A reimport
    (*existing_dir* set) keeps the existing album's ID and media IDs, and
    swaps the new copy in place of *existing_dir*. The refresh is planned on
    the staged copy when it runs: the copy's links differ from the source's.
    """

    source_dir: Path
    target_dir: Path
    existing_dir: Path | None
    generate_id: bool


def plan_album_import(
    *,
    source_dir: Path,
    gallery_dir: Path,
    existing_dir: Path | None = None,
) -> AlbumImportSteps:
    """
    Decide the steps importing *source_dir* takes, reading only.

    *existing_dir* is the gallery album a reimport replaces, ``None`` for a
    first import. The staged copy gets an ID only when neither the existing
    album (whose ID a reimport keeps) nor the source has one.

    Raises :class:`TargetExistsError` when the target directory is taken by
    another album than *existing_dir*, or
    :class:`~photree.dates.DatePrefixError` (a :class:`ValueError`) if the
    album name has no year prefix.
    """
    target_dir = compute_target_dir(gallery_dir, source_dir.name)
    if target_dir != existing_dir and target_dir.exists():
        raise TargetExistsError(target_dir)
    return AlbumImportSteps(
        source_dir=source_dir,
        target_dir=target_dir,
        existing_dir=existing_dir,
        generate_id=load_album_metadata(source_dir) is None
        and (existing_dir is None or load_album_metadata(existing_dir) is None),
    )


def carry_out_album_import(
    steps: AlbumImportSteps,
    gallery_dir: Path,
    pipeline: ImportPipeline = _DEFAULT_PIPELINE,
) -> AlbumImportResult:
    """
    Carry out *steps*: a first import, or a reimport when they name an album.

    Both build the new copy in the gallery's staging area and move it into
    place only once every stage has succeeded; see :func:`import_album` and
    :func:`reimport_album`.
    """
    match steps.existing_dir:
        case None:
            return _import_new(steps, gallery_dir, pipeline)
        case Path() as existing_dir:
            return _reimport(steps, existing_dir, gallery_dir, pipeline)


def _import_new(
    steps: AlbumImportSteps,
    gallery_dir: Path,
    pipeline: ImportPipeline,
) -> AlbumImportResult:
    staging = import_staging_dir(gallery_dir, steps.target_dir)
    with _removed_on_failure(gallery_dir, StagingKind.IMPORT, staging):
        refreshed = pipeline.build(steps, staging)
        steps.target_dir.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(steps.target_dir)
    return _import_result(steps, refreshed)


def _reimport(
    steps: AlbumImportSteps,
    existing_dir: Path,
    gallery_dir: Path,
    pipeline: ImportPipeline,
) -> AlbumImportResult:
    staging = reimport_staging_dir(gallery_dir, steps.target_dir)
    with _removed_on_failure(gallery_dir, StagingKind.REIMPORT, staging):
        refreshed = pipeline.build(steps, staging)
        leftover = swap_into_place(
            gallery_dir,
            existing_dir,
            staging,
            steps.target_dir,
        )
    return replace(_import_result(steps, refreshed), leftover_backup=leftover)


def import_album(
    *,
    source_dir: Path,
    gallery_dir: Path,
    pipeline: ImportPipeline = _DEFAULT_PIPELINE,
) -> AlbumImportResult:
    """
    Import an album directory into a gallery.

    1. Copy the album to ``<gallery_dir>/.photree/staging/import/<album_name>/``
    2. Generate album ID if missing
    3. Refresh derived data (browsable, JPEG, media IDs, EXIF cache, faces)
    4. Move the finished copy into ``<gallery_dir>/albums/YYYY/<album_name>/``

    The browsable refresh in step 3 detects that copied files use the
    wrong link mode and rebuilds them as hardlinks/symlinks.

    Raises :class:`TargetExistsError` if the target directory already exists,
    or :class:`~photree.dates.DatePrefixError` (a
    :class:`ValueError`) if the album name has no year prefix.
    """
    steps = plan_album_import(source_dir=source_dir, gallery_dir=gallery_dir)
    return carry_out_album_import(steps, gallery_dir, pipeline)


def reimport_album(
    *,
    source_dir: Path,
    gallery_dir: Path,
    existing_dir: Path,
    pipeline: ImportPipeline = _DEFAULT_PIPELINE,
) -> AlbumImportResult:
    """
    Replace an already-imported album's media with the source's.

    Preserves the existing gallery copy's ``.photree/`` metadata (album ID +
    media-id UUIDs), rebuilds derived data from the new media, and swaps the
    result into place. *existing_dir* is the album's current gallery location,
    which may differ from the recomputed target on a rename. The original copy
    is left untouched if any step fails. Once the new copy is in place, failing
    to delete the old one is not a failure: the result's
    :attr:`~AlbumImportResult.leftover_backup` names it.

    Raises :class:`TargetExistsError` when a rename would land on a directory
    that is already taken, or :class:`~photree.dates.DatePrefixError`
    (a :class:`ValueError`) if the album name has no year prefix.
    """
    steps = plan_album_import(
        source_dir=source_dir,
        gallery_dir=gallery_dir,
        existing_dir=existing_dir,
    )
    return carry_out_album_import(steps, gallery_dir, pipeline)
