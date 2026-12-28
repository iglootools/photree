"""
Import photos from macOS Image Capture into an album directory.

The album keeps every variant Image Capture exports (originals, edits, sidecars).

See docs/domain.md for the Image Capture file structure and docs/internals.md
for the album layout.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum, auto
from itertools import groupby
from pathlib import Path

from photree.album.formats import (
    IOS_IMG_EXTENSIONS,
    IOS_SIDECAR_EXTENSIONS,
    IOS_VID_EXTENSIONS,
)
from photree.album.importer.archive_copy import copy_into_archive
from photree.album.importer.collision import (
    ArchiveCollision,
    ArchiveCollisionErrorKind,
    build_archive_collision,
)
from photree.album.importer.replacement import (
    ArchivedFiles,
    other_originals,
    plan_replacement,
)
from photree.album.importer.selection import (
    SelectionSources,
    read_selection,
    write_selection_csv,
)
from photree.album.importer.staging_cleanup import remove_dir_if_only_hidden_files
from photree.album.importer.tasks import ImportTask
from photree.album.store.file_matching import pick_media_priority
from photree.album.store.media_source import (
    MediaKey,
    MediaSource,
    MediaSourceName,
    ios_img_number,
)
from photree.common.filechanges import delete_path
from photree.common.fs import file_ext, list_files


class MediaType(StrEnum):
    """Whether an iOS file is an image or a video, from its extension."""

    IMAGE = auto()
    VIDEO = auto()


def _is_img(filename: str) -> bool:
    return file_ext(filename) in IOS_IMG_EXTENSIONS


def _is_mov(filename: str) -> bool:
    return file_ext(filename) in IOS_VID_EXTENSIONS


def _is_sidecar(filename: str) -> bool:
    return file_ext(filename) in IOS_SIDECAR_EXTENSIONS


def _is_media(filename: str) -> bool:
    return _is_img(filename) or _is_mov(filename)


def _media_type(filename: str) -> MediaType | None:
    match file_ext(filename):
        case ext if ext in IOS_IMG_EXTENSIONS:
            return MediaType.IMAGE
        case ext if ext in IOS_VID_EXTENSIONS:
            return MediaType.VIDEO
        case _:
            return None


def _is_img_prefixed(filename: str) -> bool:
    return filename.lower().startswith("img_")


@dataclass(frozen=True)
class SelectionMatch:
    """
    A selection entry resolved to the Image Capture files sharing its image number.

    *orig_files* and *rendered_files* hold the media and AAE sidecars of the
    original and of the edited (``IMG_E*``) rendering.
    """

    selection_file: str
    img_number: MediaKey
    media_type: MediaType
    orig_files: tuple[str, ...]
    rendered_files: tuple[str, ...]
    # Live Photo: companion files of the opposite media type
    is_live_photo: bool = False
    companion_orig_files: tuple[str, ...] = ()
    companion_rendered_files: tuple[str, ...] = ()

    @property
    def routes_to_images(self) -> bool:
        """Live Photos always do: the image and its companion video are a unit."""
        return self.is_live_photo or self.media_type == MediaType.IMAGE


@dataclass(frozen=True)
class DedupWarning:
    """
    Several formats of one capture share a number; only *kept* is imported.

    Only the pairs Image Capture exports for one capture are deduplicated (see
    ``_dedup_one_capture``); any other set of files is refused as a collision.
    """

    img_number: MediaKey
    kept: str
    dropped: str


@dataclass(frozen=True)
class ImportPlan:
    """
    The Image Capture files to import for a selection, before any copy.

    *unmatched* lists the selection entries with no original media to import.
    """

    matches: tuple[SelectionMatch, ...]
    unmatched: tuple[str, ...]
    dedup_warnings: tuple[DedupWarning, ...] = ()


class ValidationErrorKind(StrEnum):
    """Why a selection entry cannot be imported."""

    NO_MATCHING_ORIGINAL = auto()
    MULTIPLE_ORIGINALS = auto()
    MULTIPLE_RENDERED = auto()
    ORPHAN_RENDERED_SIDECAR = auto()
    MULTIPLE_LIVE_PHOTO_COMPANIONS = auto()
    MULTIPLE_RENDERED_LIVE_PHOTO_COMPANIONS = auto()


class ValidationWarningKind(StrEnum):
    """Which optional AAE sidecar a selection entry's files lack."""

    MISSING_ORIGINAL_SIDECAR = auto()
    MISSING_RENDERED_SIDECAR = auto()


@dataclass(frozen=True)
class ValidationError:
    """
    A selection that cannot be imported.

    *files* are the Image Capture files involved (e.g. the colliding
    originals for ``MULTIPLE_ORIGINALS``), and *img_number* the number they
    share, if any was found.
    """

    selection_file: str
    kind: ValidationErrorKind
    img_number: MediaKey | None = None
    files: tuple[str, ...] = ()


@dataclass(frozen=True)
class ValidationWarning:
    """A selection that imports, but whose *file* lacks its optional AAE sidecar."""

    selection_file: str
    kind: ValidationWarningKind
    file: str


@dataclass(frozen=True)
class IosSourceImportResult:
    """
    The outcome of importing one iOS media source.

    *unprocessed* lists selection entries whose image number was imported but
    that are still present in the staging dir or CSV after cleanup. A
    leftover entry would make the next ``album import`` collide with the
    media it already brought in, so a non-empty value is reported as a
    failure.
    """

    media_source_name: MediaSourceName
    plan: ImportPlan
    processed: frozenset[str]
    unprocessed: tuple[str, ...]


def _group_by_number(files: Iterable[str]) -> dict[MediaKey, list[str]]:
    """Group filenames by image number, preserving their relative order."""
    by_number = sorted(files, key=ios_img_number)
    return {num: list(group) for num, group in groupby(by_number, key=ios_img_number)}


def _build_ic_index(image_capture_files: list[str]) -> dict[MediaKey, list[str]]:
    return _group_by_number(f for f in image_capture_files if _is_img_prefixed(f))


# The format pairs Image Capture exports for one capture, taken as one photo rather
# than a collision (docs/internals.md, iOS selection).
_RAW_EXTENSIONS = frozenset({".dng"})
_PROCESSED_EXTENSIONS = frozenset({".heic", ".heif", ".jpeg", ".jpg"})
_HEIC_EXTENSIONS = frozenset({".heic"})
_JPEG_EXTENSIONS = frozenset({".jpeg", ".jpg"})


def _is_pair(files: list[str], first: frozenset[str], second: frozenset[str]) -> bool:
    """Return whether *files* are exactly one file of *first* and one of *second*."""
    match [file_ext(f) for f in files]:
        case [a, b]:
            return (a in first and b in second) or (b in first and a in second)
        case _:
            return False


def _is_one_original_capture(files: list[str]) -> bool:
    """Return whether *files* are a DNG and the HEIC or JPEG Photos keeps with it."""
    return _is_pair(files, _RAW_EXTENSIONS, _PROCESSED_EXTENSIONS)


def _is_one_rendered_capture(files: list[str]) -> bool:
    """Return whether *files* are one edit rendered as both HEIC and JPEG."""
    return _is_pair(files, _HEIC_EXTENSIONS, _JPEG_EXTENSIONS)


def _dedup_one_capture(
    files: tuple[str, ...],
    is_primary: Callable[[str], bool],
    is_one_capture: Callable[[list[str]], bool],
) -> tuple[tuple[str, ...], tuple[DedupWarning, ...]]:
    """
    Keep the best format of each number whose media files are one capture.

    A number whose media files *is_one_capture* accepts keeps its best format
    (:func:`pick_media_priority`: DNG, then HEIC), with a warning per dropped
    file. Any other set of several media files is kept whole, so that
    validation refuses it as a collision rather than the import silently
    dropping a photo. Sidecar (AAE) files are never deduplicated.

    Returns ``(files, warnings)``.
    """
    media_by_number = sorted(
        _group_by_number(f for f in files if is_primary(f)).items(),
    )
    kept_by_number = {
        num: (
            [pick_media_priority(candidates)]
            if len(candidates) > 1 and is_one_capture(candidates)
            else candidates
        )
        for num, candidates in media_by_number
    }
    warnings = tuple(
        DedupWarning(img_number=num, kept=kept_by_number[num][0], dropped=f)
        for num, candidates in media_by_number
        for f in candidates
        if f not in kept_by_number[num]
    )
    kept = tuple(f for candidates in kept_by_number.values() for f in candidates)
    non_media = tuple(f for f in files if not is_primary(f))
    return (*kept, *non_media), warnings


def _classify_ic_files(
    ic_files: list[str],
    media_type: MediaType,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[DedupWarning, ...]]:
    """
    Split Image Capture files into originals and edits, media and sidecars.

    The formats of one capture are deduplicated (:func:`_dedup_one_capture`);
    any other several originals or edits of a number are kept, for validation
    to refuse.

    Note: AAE sidecars for videos are unconfirmed but accepted
    to avoid false failures if Apple changes the format.
    """
    match media_type:
        case MediaType.IMAGE:
            is_primary = _is_img
        case MediaType.VIDEO:
            is_primary = _is_mov

    raw_orig = tuple(
        f
        for f in ic_files
        if (
            (is_primary(f) and not f.lower().startswith("img_e"))
            or (_is_sidecar(f) and not f.lower().startswith("img_o"))
        )
    )
    raw_rendered = tuple(
        f
        for f in ic_files
        if (
            (is_primary(f) and f.lower().startswith("img_e"))
            or (_is_sidecar(f) and f.lower().startswith("img_o"))
        )
    )

    orig, orig_warnings = _dedup_one_capture(
        raw_orig,
        is_primary,
        _is_one_original_capture,
    )
    rendered, rendered_warnings = _dedup_one_capture(
        raw_rendered,
        is_primary,
        _is_one_rendered_capture,
    )

    return orig, rendered, (*orig_warnings, *rendered_warnings)


def _companion_type(media_type: MediaType) -> MediaType:
    match media_type:
        case MediaType.IMAGE:
            return MediaType.VIDEO
        case MediaType.VIDEO:
            return MediaType.IMAGE


def _build_match(
    sel_file: str,
    media_type: MediaType,
    ic_files: list[str],
) -> tuple[SelectionMatch | None, tuple[DedupWarning, ...]]:
    """Resolve *sel_file* against the IC files sharing its number."""
    orig, rendered, dedup_warnings = _classify_ic_files(ic_files, media_type)
    if not any(_is_media(f) for f in orig):
        return None, dedup_warnings
    else:
        comp_orig, comp_rendered, comp_dedup = _classify_ic_files(
            ic_files,
            _companion_type(media_type),
        )
        has_companion = any(_is_media(f) for f in comp_orig)
        return SelectionMatch(
            selection_file=sel_file,
            img_number=ios_img_number(sel_file),
            media_type=media_type,
            orig_files=orig,
            rendered_files=rendered,
            is_live_photo=has_companion,
            companion_orig_files=comp_orig if has_companion else (),
            companion_rendered_files=comp_rendered if has_companion else (),
        ), (*dedup_warnings, *comp_dedup)


def _match_selection_file(
    sel_file: str,
    ic_index: dict[MediaKey, list[str]],
) -> tuple[SelectionMatch | None, tuple[DedupWarning, ...]]:
    """
    Match a single selection file to its IC files.

    Returns ``(None, warnings)`` when it matches none.
    """
    match _media_type(sel_file):
        case None:
            return None, ()
        case media_type:
            return _build_match(
                sel_file,
                media_type,
                ic_index.get(ios_img_number(sel_file), []),
            )


def plan_import(
    selection_files: list[str],
    image_capture_files: list[str],
) -> ImportPlan:
    """
    Plan which Image Capture files to import for a selection.

    Selection files may be JPEG even if IC originals are HEIC: matching is by
    number.
    """
    ic_index = _build_ic_index(image_capture_files)
    results = [
        (sel_file, *_match_selection_file(sel_file, ic_index))
        for sel_file in selection_files
    ]

    return ImportPlan(
        matches=tuple(m for _, m, _ in results if m is not None),
        unmatched=tuple(sel_file for sel_file, m, _ in results if m is None),
        dedup_warnings=tuple(w for _, _, warnings in results for w in warnings),
    )


def _error_if(
    *,
    condition: bool,
    match: SelectionMatch,
    kind: ValidationErrorKind,
    files: list[str],
) -> list[ValidationError]:
    return (
        [ValidationError(match.selection_file, kind, match.img_number, tuple(files))]
        if condition
        else []
    )


def _validate_companion(match: SelectionMatch) -> list[ValidationError]:
    comp_media = [f for f in match.companion_orig_files if _is_media(f)]
    comp_rendered_media = [f for f in match.companion_rendered_files if _is_media(f)]
    return [
        *_error_if(
            condition=len(comp_media) > 1,
            match=match,
            kind=ValidationErrorKind.MULTIPLE_LIVE_PHOTO_COMPANIONS,
            files=comp_media,
        ),
        *_error_if(
            condition=len(comp_rendered_media) > 1,
            match=match,
            kind=ValidationErrorKind.MULTIPLE_RENDERED_LIVE_PHOTO_COMPANIONS,
            files=comp_rendered_media,
        ),
    ]


def _match_errors(match: SelectionMatch) -> list[ValidationError]:
    orig_media = [f for f in match.orig_files if _is_media(f)]
    rendered_media = [f for f in match.rendered_files if _is_media(f)]
    rendered_sidecars = [f for f in match.rendered_files if _is_sidecar(f)]
    return [
        # Multiple originals suggest a number collision (e.g. airdropped files
        # sharing the same numeric ID as a camera-taken photo).
        *_error_if(
            condition=len(orig_media) > 1,
            match=match,
            kind=ValidationErrorKind.MULTIPLE_ORIGINALS,
            files=orig_media,
        ),
        *_error_if(
            condition=len(rendered_media) > 1,
            match=match,
            kind=ValidationErrorKind.MULTIPLE_RENDERED,
            files=rendered_media,
        ),
        # Rendered sidecar without rendered media is orphaned edit data.
        *_error_if(
            condition=bool(rendered_sidecars) and not rendered_media,
            match=match,
            kind=ValidationErrorKind.ORPHAN_RENDERED_SIDECAR,
            files=rendered_sidecars[:1],
        ),
        *(_validate_companion(match) if match.is_live_photo else []),
    ]


def _match_warnings(match: SelectionMatch) -> list[ValidationWarning]:
    """AAE sidecars are optional in Image Capture exports — warn, don't block."""
    orig_heic = [f for f in match.orig_files if file_ext(f) == ".heic"]
    orig_aae = [f for f in match.orig_files if _is_sidecar(f)]
    rendered_media = [f for f in match.rendered_files if _is_media(f)]
    rendered_sidecars = [f for f in match.rendered_files if _is_sidecar(f)]
    return [
        *(
            [
                ValidationWarning(
                    match.selection_file,
                    ValidationWarningKind.MISSING_ORIGINAL_SIDECAR,
                    orig_heic[0],
                ),
            ]
            if orig_heic and not orig_aae
            else []
        ),
        *(
            [
                ValidationWarning(
                    match.selection_file,
                    ValidationWarningKind.MISSING_RENDERED_SIDECAR,
                    rendered_media[0],
                ),
            ]
            if rendered_media and not rendered_sidecars
            else []
        ),
    ]


def validate_import_plan(
    plan: ImportPlan,
) -> tuple[list[ValidationError], list[ValidationWarning]]:
    """Validate an import plan. Returns (errors, warnings)."""
    errors = [
        *(
            ValidationError(f, ValidationErrorKind.NO_MATCHING_ORIGINAL)
            for f in plan.unmatched
        ),
        *(e for m in plan.matches for e in _match_errors(m)),
    ]
    warnings = [w for m in plan.matches for w in _match_warnings(m)]
    return errors, warnings


def _archive_numbers(directory: Path) -> set[MediaKey]:
    return {
        ios_img_number(f)
        for f in list_files(directory)
        if _is_media(f) or _is_sidecar(f)
    }


def find_ios_collision(
    album_dir: Path,
    ms: MediaSource,
    plan: ImportPlan,
    image_capture_dir: Path,
    *,
    replace: bool = False,
) -> ArchiveCollision | None:
    """
    Find a selected image number the archive already holds.

    With *replace*, only one whose original differs is a collision.

    Matched by image number regardless of extension, in the original and the
    edit dirs alike: an edit left without its original would otherwise be
    overwritten by the copy, and deleted by its rollback. Live Photos are
    checked against the image dirs since both of their files land there.
    The collision tells apart numbers whose Image Capture files an
    interrupted import already copied
    (:func:`~photree.album.importer.collision.build_archive_collision`).
    """
    if replace:
        return _other_original_collision(album_dir, ms, plan, image_capture_dir)
    incoming_img = {m.img_number for m in plan.matches if m.routes_to_images}
    incoming_vid = {m.img_number for m in plan.matches if not m.routes_to_images}
    archive_img = _archive_numbers(album_dir / ms.orig_img_dir) | _archive_numbers(
        album_dir / ms.edit_img_dir,
    )
    archive_vid = _archive_numbers(album_dir / ms.orig_vid_dir) | _archive_numbers(
        album_dir / ms.edit_vid_dir,
    )
    collisions = sorted((incoming_img & archive_img) | (incoming_vid & archive_vid))
    return build_archive_collision(
        ms,
        collisions,
        [
            copy
            for match in plan.matches
            if match.img_number in collisions
            for copy in _match_copies(album_dir, ms, image_capture_dir, match)
        ],
    )


def _archive_dirs(ms: MediaSource, *, images: bool) -> tuple[str, str]:
    """Return the original and edit dirs of the archive's *images*, or its videos."""
    return (
        (ms.orig_img_dir, ms.edit_img_dir)
        if images
        else (ms.orig_vid_dir, ms.edit_vid_dir)
    )


def _archived_files(
    album_dir: Path,
    ms: MediaSource,
    plan: ImportPlan,
) -> ArchivedFiles:
    """Return what the archive holds under the image numbers *plan* matched."""
    originals, edits = (
        tuple(
            album_dir / subdir / f
            for images in (True, False)
            for numbers in [
                {m.img_number for m in plan.matches if m.routes_to_images is images},
            ]
            for subdir in [_archive_dirs(ms, images=images)[position]]
            for f in list_files(album_dir / subdir)
            if ios_img_number(f) in numbers and (_is_media(f) or _is_sidecar(f))
        )
        for position in (0, 1)
    )
    return ArchivedFiles(
        originals=tuple(f for f in originals if _is_media(f.name)),
        original_sidecars=tuple(f for f in originals if _is_sidecar(f.name)),
        edits=edits,
    )


def _other_original_collision(
    album_dir: Path,
    ms: MediaSource,
    plan: ImportPlan,
    image_capture_dir: Path,
) -> ArchiveCollision | None:
    """Find the selected numbers under which the archive holds another original."""
    others = other_originals(
        [
            c
            for match in plan.matches
            for c in _match_copies(album_dir, ms, image_capture_dir, match)
        ],
        _archived_files(album_dir, ms, plan),
    )
    return (
        ArchiveCollision(
            ms,
            tuple(sorted({ios_img_number(f.name) for f in others})),
            ArchiveCollisionErrorKind.OTHER_ORIGINAL,
        )
        if others
        else None
    )


def plan_ios_task(task: ImportTask, image_capture_files: list[str]) -> ImportPlan:
    """Plan an iOS task from its merged selection; see :func:`plan_import`."""
    sources = read_selection(task.selection_dir, task.selection_csv)
    return plan_import(list(sources.merged), image_capture_files)


def _match_copies(
    album_dir: Path,
    ms: MediaSource,
    image_capture_dir: Path,
    match: SelectionMatch,
) -> list[tuple[Path, Path]]:
    """``(Image Capture file, archive dir)`` for every file of *match*."""
    orig_dir, rendered_dir = _archive_dirs(ms, images=match.routes_to_images)
    return [
        *(
            (image_capture_dir / f, album_dir / orig_dir)
            for f in (*match.orig_files, *match.companion_orig_files)
        ),
        *(
            (image_capture_dir / f, album_dir / rendered_dir)
            for f in (*match.rendered_files, *match.companion_rendered_files)
        ),
    ]


def _consume_selection(
    task: ImportTask,
    sources: SelectionSources,
    processed_numbers: frozenset[MediaKey],
) -> None:
    """
    Remove every selection entry whose image number was imported.

    Removal is by image number rather than by the merged filename: the merge
    keeps one entry per number, so a Live Photo exported as both
    ``IMG_0001.HEIC`` and ``IMG_0001.MOV``, or a number listed in both the dir
    and the CSV, would otherwise leave entries behind that collide with the
    imported media on the next run. The directory is removed once nothing but
    hidden files is left in it; the CSV is deleted once all of its numbers
    are processed, and otherwise rewritten with the remaining rows.
    """
    if task.selection_dir is not None:
        for f in sources.dir_files:
            if ios_img_number(f) in processed_numbers:
                delete_path(task.selection_dir / f, missing_ok=True)
        remove_dir_if_only_hidden_files(task.selection_dir)
    if task.selection_csv is not None and sources.csv_files:
        remaining = [
            f for f in sources.csv_files if ios_img_number(f) not in processed_numbers
        ]
        if remaining:
            write_selection_csv(task.selection_csv, remaining)
        else:
            delete_path(task.selection_csv, missing_ok=True)


def _leftover_entries(
    task: ImportTask,
    processed_numbers: frozenset[MediaKey],
) -> tuple[str, ...]:
    """Return the selection entries still present for a number that was imported."""
    sources = read_selection(task.selection_dir, task.selection_csv)
    return tuple(
        sorted(
            {
                f
                for f in (*sources.dir_files, *sources.csv_files)
                if ios_img_number(f) in processed_numbers
            },
        ),
    )


@dataclass(frozen=True)
class IosSourceImportPlan:
    """
    What importing one iOS media source does, decided before anything is copied.

    *matches* pairs each selection entry with its Image Capture files;
    *copies* lists each file copied, with the archive directory it goes to, and
    *replaced* the archived files they take the place of. *replaces* says that
    the copies may join photos the archive already holds.
    *selection* is the selection read, whose imported entries are removed.
    """

    task: ImportTask
    selection: SelectionSources
    matches: ImportPlan
    copies: tuple[tuple[Path, Path], ...]
    replaced: tuple[Path, ...] = ()
    replaces: bool = False

    @property
    def processed_numbers(self) -> frozenset[MediaKey]:
        """Return the image numbers the import brings in."""
        return frozenset(m.img_number for m in self.matches.matches)

    def result(self, unprocessed: tuple[str, ...] = ()) -> IosSourceImportResult:
        """Return the import's result, with the *unprocessed* entries left behind."""
        return IosSourceImportResult(
            media_source_name=self.task.media_source.name,
            plan=self.matches,
            processed=frozenset(m.selection_file for m in self.matches.matches),
            unprocessed=unprocessed,
        )


def plan_ios_source_import(
    album_dir: Path,
    task: ImportTask,
    image_capture_dir: Path,
    image_capture_files: list[str],
    *,
    replace: bool = False,
) -> IosSourceImportPlan:
    """
    Match one iOS media source's selection with Image Capture, copying nothing.

    With *replace*, the numbers the archive already holds are replaced
    (:func:`~photree.album.importer.replacement.plan_replacement`).

    Raises :class:`~photree.album.importer.selection.SelectionCsvError` when
    the selection CSV cannot be read.
    """
    ms = task.media_source
    sources = read_selection(task.selection_dir, task.selection_csv)
    matches = plan_import(list(sources.merged), image_capture_files)
    replacement = plan_replacement(
        [
            c
            for match in matches.matches
            for c in _match_copies(album_dir, ms, image_capture_dir, match)
        ],
        _archived_files(album_dir, ms, matches) if replace else ArchivedFiles(),
    )
    return IosSourceImportPlan(
        task=task,
        selection=sources,
        matches=matches,
        copies=replacement.copies,
        replaced=replacement.removed,
        replaces=replace,
    )


def carry_out_ios_source_import(
    album_dir: Path,
    plan: IosSourceImportPlan,
) -> IosSourceImportResult:
    """
    Import one iOS media source from Image Capture, as *plan* says.

    Copies matched originals and edits into the ``ios-<name>/`` archive, all
    or nothing (:func:`~photree.album.importer.archive_copy.copy_into_archive`),
    then removes processed selection entries from the staging dir and CSV.

    The archive collision check (:func:`find_ios_collision`) is the caller's
    job, before any mutation: :func:`photree.album.importer.album_import.run_import`
    runs it for every task up front. Browsable, JPEG, and other derived data
    are refreshed once by that orchestrator after all sources are imported.
    """
    copy_into_archive(album_dir, plan.copies, replacing=plan.replaced)
    _consume_selection(plan.task, plan.selection, plan.processed_numbers)
    return plan.result(_leftover_entries(plan.task, plan.processed_numbers))
