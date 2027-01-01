"""Planning, checking and executing album renames from an edited CSV."""

import csv
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.album.id import parse_album_external_id
from photree.album.naming import (
    ParsedAlbumName,
    check_album_naming,
    normalize_album_name,
    parse_album_name,
    reconstruct_name,
)
from photree.album.store.hidden_names import (
    rename_staging_dir,
)
from photree.common.filechanges import make_dirs, rename_path
from photree.common.kebab import kebab
from photree.common.unicode import nfc
from photree.foundation.external_id import InvalidExternalIdError
from photree.foundation.ids import AlbumId
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules
from photree.foundation.naming import NamingIssue, check_name_fields
from photree.foundation.staging import StagingKind, prune_staging_dir

type NameRulesFor = Callable[[Path], NameRules]
"""Give the naming rules of the gallery an album is in."""


@dataclass(frozen=True)
class RenameAction:
    """One planned rename of an album directory within its parent."""

    album_path: Path
    current_name: str
    new_name: str

    @property
    def target(self) -> Path:
        """Return the album's path after the rename."""
        return self.album_path.parent / self.new_name


class RenamePlanErrorKind(StrEnum):
    """Why a CSV row cannot be turned into a rename."""

    EMPTY_ID = auto()
    INVALID_ID = auto()
    ID_NOT_FOUND = auto()
    UNPARSEABLE_NAME = auto()
    EMPTY_TITLE = auto()
    DUPLICATE_ID = auto()
    PATH_SEPARATOR = auto()
    AMBIGUOUS_NAME = auto()
    INVALID_NAME = auto()


@dataclass(frozen=True)
class RenamePlanError:
    """
    An invalid CSV row.

    ``row`` is the 1-based data row (the header is not counted).
    ``album_name`` is set when the row's album was found, and ``new_name``
    when the name the row asks for was built but cannot be used.
    ``naming_issues`` holds what is wrong with the fields of an
    INVALID_NAME row.
    """

    kind: RenamePlanErrorKind
    row: int
    external_id: str
    album_name: str | None = None
    new_name: str | None = None
    naming_issues: tuple[NamingIssue, ...] = ()


RENAME_CSV_COLUMNS = ("id", "series", "title", "location")
"""The columns a rename CSV must have; the others are ignored."""


class RenameCsvColumnsError(ValueError):
    """
    A rename CSV lacks some of :data:`RENAME_CSV_COLUMNS`.

    Refused rather than read as empty values, which would strip that field
    from every album's name.
    """

    def __init__(self, missing: tuple[str, ...]) -> None:
        """Build the error from the required columns the header lacks."""
        self.missing = missing
        super().__init__(f"Missing CSV column(s): {', '.join(missing)}")


class RenameCsvFormatErrorKind(StrEnum):
    """Why a rename CSV cannot be read as CSV at all."""

    NOT_UTF8 = auto()
    MALFORMED = auto()


class RenameCsvFormatError(ValueError):
    """
    A rename CSV is not UTF-8 text, or the CSV parser rejects it.

    *line* is the line the parser stopped at (``None`` when the file is not
    UTF-8), and *cause* the parser's error for a malformed file.
    """

    def __init__(
        self,
        kind: RenameCsvFormatErrorKind,
        *,
        line: int | None = None,
        cause: csv.Error | None = None,
    ) -> None:
        """Build the error from its *kind*, and where and why parsing stopped."""
        self.kind = kind
        self.line = line
        self.cause = cause
        super().__init__(f"Unreadable rename CSV: {kebab(kind)}")


def validate_rename_csv_columns(fieldnames: Sequence[str] | None) -> None:
    """
    Check that a CSV header has every column a rename needs.

    *fieldnames* is ``None`` for a file without a header line. Raises
    :class:`RenameCsvColumnsError` naming the missing columns.
    """
    present = set(fieldnames or ())
    missing = tuple(c for c in RENAME_CSV_COLUMNS if c not in present)
    if missing:
        raise RenameCsvColumnsError(missing)


def _has_mutable_changes(
    parsed: ParsedAlbumName,
    series: str | None,
    title: str,
    location: str | None,
) -> bool:
    return (
        nfc(parsed.series or "") != nfc(series or "")
        or nfc(parsed.title) != nfc(title)
        or nfc(parsed.location or "") != nfc(location or "")
    )


def _parse_album_id(external_id: str) -> AlbumId | None:
    try:
        return parse_album_external_id(external_id)
    except InvalidExternalIdError:
        return None


def _locate(
    row_number: int,
    external_id: str,
    index: Mapping[AlbumId, Path],
) -> Path | RenamePlanError:
    """Return the album a row refers to, or why it cannot be found."""
    if not external_id:
        return RenamePlanError(RenamePlanErrorKind.EMPTY_ID, row_number, "")
    internal_id = _parse_album_id(external_id)
    if internal_id is None:
        return RenamePlanError(RenamePlanErrorKind.INVALID_ID, row_number, external_id)
    album_path = index.get(internal_id)
    return (
        album_path
        if album_path is not None
        else RenamePlanError(RenamePlanErrorKind.ID_NOT_FOUND, row_number, external_id)
    )


def _row_id(row: Mapping[str, str]) -> str:
    return (row.get("id") or "").strip()


def _plan_row(
    row_number: int,
    row: Mapping[str, str],
    index: Mapping[AlbumId, Path],
    name_rules_for: NameRulesFor,
) -> RenameAction | RenamePlanError | None:
    """
    Process a single CSV row.

    Returns a :class:`RenameAction` when a rename is needed, a
    :class:`RenamePlanError` when the row is invalid, or ``None`` when no
    change is needed.
    """
    external_id = _row_id(row)
    located = _locate(row_number, external_id, index)
    if isinstance(located, RenamePlanError):
        return located

    parsed = parse_album_name(located.name)
    csv_series = (row.get("series") or "").strip() or None
    csv_title = (row.get("title") or "").strip()
    csv_location = (row.get("location") or "").strip() or None
    match parsed:
        case None:
            kind = RenamePlanErrorKind.UNPARSEABLE_NAME
            return RenamePlanError(kind, row_number, external_id, located.name)
        case _ if not csv_title:
            kind = RenamePlanErrorKind.EMPTY_TITLE
            return RenamePlanError(kind, row_number, external_id, located.name)
        case _ if not _has_mutable_changes(parsed, csv_series, csv_title, csv_location):
            return None
        case _:
            wanted = ParsedAlbumName(
                date=parsed.date,
                part=parsed.part,
                private=parsed.private,
                series=csv_series,
                title=csv_title,
                location=csv_location,
            )
            return _plan_rename(
                row_number,
                external_id,
                located,
                wanted,
                name_rules_for(located),
            )


def _rename_to(album_path: Path, name: str) -> RenameAction | None:
    return (
        RenameAction(album_path, album_path.name, name)
        if name != album_path.name
        else None
    )


def plan_normalized_names(
    directories: Iterable[Path],
    normalize: Callable[[Path], str],
) -> tuple[RenameAction, ...]:
    """
    Return the renames giving each directory the name *normalize* returns for it.

    Names are compared as they are stored, so one whose accents are only in
    another Unicode form is renamed too.
    """
    return tuple(
        action
        for directory in directories
        if (action := _rename_to(directory, normalize(directory))) is not None
    )


def _find_new_issues(
    current_name: str,
    new_name: str,
    wanted: ParsedAlbumName,
    rules: NameRules,
) -> tuple[NamingIssue, ...]:
    """
    Return the naming rules *new_name* breaks, less those the CSV cannot fix.

    The date, the part and the tags are not the CSV's to change, so an issue
    the album already had with them does not refuse a better title.
    """
    field_issues = check_name_fields(
        title=wanted.title,
        series=wanted.series,
        location=wanted.location,
    )
    known = {*check_album_naming(current_name, rules), *field_issues}
    return (
        *field_issues,
        *(i for i in check_album_naming(new_name, rules) if i not in known),
    )


def _plan_rename(
    row_number: int,
    external_id: str,
    album_path: Path,
    wanted: ParsedAlbumName,
    rules: NameRules,
) -> RenameAction | RenamePlanError | None:
    """
    Return the rename to *wanted*'s normalized name, or why it cannot be used.

    ``None`` when the album has that name already.

    A ``/`` would make the target a path into a directory that does not
    exist. A field holding a separator (`` - ``, `` @ ``) or a tag builds a
    name that parses back to other fields: ``Paris @ Night`` as a title
    reads back as title ``Paris`` at location ``Night``, and ``A - B`` as
    series ``A``.
    A field that reads back unchanged can still break a naming rule, such
    as a stray ``@`` in ``Paris@Night``, or a title ending with ``-``, which
    makes ``- @`` of the start of the location.
    """
    new_name = reconstruct_name(wanted)
    normalized = normalize_album_name(new_name, rules)
    naming_issues = _find_new_issues(album_path.name, normalized, wanted, rules)
    match new_name:
        case _ if "/" in new_name:
            kind = RenamePlanErrorKind.PATH_SEPARATOR
        case _ if parse_album_name(new_name) != wanted:
            kind = RenamePlanErrorKind.AMBIGUOUS_NAME
        case _ if naming_issues:
            kind = RenamePlanErrorKind.INVALID_NAME
        case _:
            return _rename_to(album_path, normalized)
    return RenamePlanError(
        kind,
        row_number,
        external_id,
        album_path.name,
        new_name,
        naming_issues if kind is RenamePlanErrorKind.INVALID_NAME else (),
    )


def plan_renames_from_csv(
    rows: list[dict[str, str]],
    index: Mapping[AlbumId, Path],
    name_rules_for: NameRulesFor = lambda _: NO_REPLACEMENTS,
) -> tuple[tuple[RenameAction, ...], tuple[RenamePlanError, ...]]:
    """
    Plan album renames from CSV rows against the album index.

    Each row must contain ``id``, ``series``, ``title``, ``location`` columns
    (see :func:`validate_rename_csv_columns`). Other columns are ignored.
    Immutable fields (``date``, ``part``, ``private``) come from the current
    on-disk album name. Every row of an ID that appears more than once is an
    error: the rows would plan two renames of the same album. The new names are
    normalized, with the rules *name_rules_for* gives for each album.

    Returns ``(actions, errors)``.
    """
    id_counts = Counter(_row_id(row) for row in rows)
    results = [
        RenamePlanError(RenamePlanErrorKind.DUPLICATE_ID, n, _row_id(row))
        if _row_id(row) and id_counts[_row_id(row)] > 1
        else _plan_row(n, row, index, name_rules_for)
        for n, row in enumerate(rows, start=1)
    ]
    actions = tuple(r for r in results if isinstance(r, RenameAction))
    errors = tuple(r for r in results if isinstance(r, RenamePlanError))
    return actions, errors


class RenameCollisionError(ValueError):
    """A rename target clashes with an existing directory or another planned rename."""

    def __init__(self, current_name: str, new_name: str) -> None:
        """Build the error from the album's current name and its colliding new name."""
        self.current_name = current_name
        self.new_name = new_name
        super().__init__(
            f"Collision: {current_name} → {new_name} conflicts with existing directory",
        )


def check_rename_collisions(actions: tuple[RenameAction, ...]) -> None:
    """
    Check for target directory collisions among planned renames.

    Raises :class:`RenameCollisionError` if any target conflicts with an
    existing directory that is not itself being renamed, or if two renames
    share a target. Swaps (A↔B) and chains (A→B→C) are fine:
    :func:`execute_renames` moves everything aside before placing it. So is a
    change of case alone on a case-insensitive filesystem, where the target
    already exists as the album itself.
    """
    renamed_resolved = {a.album_path.resolve() for a in actions}
    target_counts = Counter(a.target.resolve() for a in actions)
    collision = next(
        (
            action
            for action in actions
            if target_counts[action.target.resolve()] > 1
            or (
                action.target.exists()
                # Not a resolve() comparison: it keeps the spelling it is
                # given, so on a case-insensitive filesystem "2024 - Trip"
                # and "2024 - trip" differ though they are one directory.
                and not action.target.samefile(action.album_path)
                and action.target.resolve() not in renamed_resolved
            )
        ),
        None,
    )
    if collision is not None:
        raise RenameCollisionError(collision.current_name, collision.new_name)


# ---------------------------------------------------------------------------
# Execution (two-phase, so swaps and chains cannot trip over each other)
# ---------------------------------------------------------------------------


class RenamePhase(StrEnum):
    """Where a rename run failed."""

    STAGE = auto()  # moving an album aside to its staging name
    FINALIZE = auto()  # moving a staged album to its new name


@dataclass(frozen=True)
class RenameFailure:
    """
    Why a rename run stopped.

    Every rename done before the failure is rolled back (best effort);
    ``stranded`` lists the directories that could not be put back, each with
    the path it belongs at, and needs manual attention (empty when the
    rollback was complete). ``cause`` is the error that stopped the run: an
    :class:`OSError`, or the :class:`KeyboardInterrupt` of a Ctrl-C.
    """

    action: RenameAction
    phase: RenamePhase
    cause: BaseException
    stranded: tuple[tuple[Path, Path], ...] = ()


@dataclass(frozen=True)
class RenameExecution:
    """
    Outcome of a rename run.

    ``renamed`` is the number of albums renamed: all of them on success, zero
    on failure, since the renames done are rolled back.
    """

    renamed: int
    failure: RenameFailure | None = None


class RenameInterruptedError(KeyboardInterrupt):
    """
    A rename run was interrupted (Ctrl-C), after rolling back what it had done.

    Still a :class:`KeyboardInterrupt` to every caller; ``failure`` says where
    the run stopped and lists the paths the rollback could not put back.
    """

    def __init__(self, failure: RenameFailure) -> None:
        """Build the error from the rolled-back run's failure."""
        self.failure = failure
        super().__init__(f"Rename interrupted while renaming {failure.action}")


type RenameFn = Callable[[Path, Path], object]
"""Move a directory from its first path to its second, like :func:`rename_path`."""


def _rename_all(
    moves: list[tuple[Path, Path]],
    rename: RenameFn,
) -> tuple[int, BaseException | None]:
    """
    Perform the moves in order, stopping at the first failure.

    Returns how many moves were done and what stopped the run: an
    :class:`OSError`, or an interruption such as :class:`KeyboardInterrupt`,
    which :func:`execute_renames` re-raises once it has rolled back.
    """
    # A per-item try/except that must stop the run cannot be a comprehension.
    for done, (src, dst) in enumerate(moves):
        # Every exception, not only OSError: the caller rolls back the moves
        # done, then re-raises an interruption.
        try:
            make_dirs(dst.parent)
            rename(src, dst)
        except BaseException as exc:
            return done, exc
    return len(moves), None


def _undo(
    moves: list[tuple[Path, Path]],
    rename: RenameFn,
) -> tuple[tuple[Path, Path], ...]:
    """
    Reverse each ``(src, dst)`` move; return those that could not be reversed.

    Each is returned as ``(dst, src)``: where the directory is, then where it
    belongs.
    """
    return tuple(
        (dst, src)
        for src, dst in moves
        if _rename_all([(dst, src)], rename)[1] is not None
    )


def _failed_staging(
    actions: tuple[RenameAction, ...],
    temps: list[Path],
    staged: int,
    exc: BaseException,
    rename: RenameFn,
) -> RenameExecution:
    sources = [a.album_path for a in actions]
    stranded = _undo(list(zip(sources[:staged], temps[:staged], strict=True)), rename)
    failure = RenameFailure(actions[staged], RenamePhase.STAGE, exc, stranded)
    return RenameExecution(renamed=0, failure=failure)


def _failed_finalizing(
    actions: tuple[RenameAction, ...],
    temps: list[Path],
    done: int,
    exc: BaseException,
    rename: RenameFn,
) -> RenameExecution:
    finals = [a.target for a in actions]
    unrestored = {
        final
        for final, _ in _undo(
            list(zip(temps[:done], finals[:done], strict=True)),
            rename,
        )
    }
    # Albums whose final name could not be undone are not in staging either:
    # they are left at their new name, and belong back at their old one.
    restorable = [
        (a.album_path, temp)
        for a, temp, final in zip(actions, temps, finals, strict=True)
        if final not in unrestored
    ]
    stranded = (
        *((a.target, a.album_path) for a in actions if a.target in unrestored),
        *_undo(restorable, rename),
    )
    failure = RenameFailure(actions[done], RenamePhase.FINALIZE, exc, stranded)
    return RenameExecution(renamed=0, failure=failure)


def _rolled_back(exc: BaseException, execution: RenameExecution) -> RenameExecution:
    """
    Return the rolled-back *execution* of a run an :class:`OSError` stopped.

    Re-raise anything else that stopped it: a :class:`KeyboardInterrupt` as a
    :class:`RenameInterruptedError` carrying the failure, the rest as it is.
    """
    match exc, execution.failure:
        case OSError(), _:
            return execution
        case KeyboardInterrupt(), RenameFailure() as failure:
            raise RenameInterruptedError(failure) from exc
        case _:
            raise exc


def execute_renames(
    actions: tuple[RenameAction, ...],
    *,
    staging_root_fn: Callable[[Path], Path],
    rename: RenameFn = rename_path,
) -> RenameExecution:
    """
    Execute planned renames, all or nothing (best effort).

    Every album is first moved to the staging area (see
    :func:`rename_staging_dir`) of the root *staging_root_fn* gives for it,
    then to its new name. Renaming in place would fail on a swap (A↔B) or a
    chain (A→B, B→C) as soon as a target is still occupied by an album that
    has not moved yet, leaving the gallery half-renamed. With the albums on
    another filesystem than the staging area, the first move fails, and is
    the only one rolled back.

    A run stopped by an :class:`OSError` is rolled back and returned with its
    failure. One stopped by anything else, such as Ctrl-C, is rolled back
    too, then the exception is re-raised: a :class:`KeyboardInterrupt` as a
    :class:`RenameInterruptedError` carrying the failure, so albums are never
    left in the staging area unreported.
    """
    roots = [staging_root_fn(a.album_path) for a in actions]
    temps = [
        rename_staging_dir(root, i, a.album_path)
        for i, (a, root) in enumerate(zip(actions, roots, strict=True))
    ]
    try:
        return _staged_and_renamed(actions, temps, rename)
    finally:
        for root in set(roots):
            prune_staging_dir(root, StagingKind.RENAMING)


def _staged_and_renamed(
    actions: tuple[RenameAction, ...],
    temps: list[Path],
    rename: RenameFn,
) -> RenameExecution:
    staged, exc = _rename_all(
        [(a.album_path, t) for a, t in zip(actions, temps, strict=True)],
        rename,
    )
    if exc is not None:
        return _rolled_back(
            exc,
            _failed_staging(actions, temps, staged, exc, rename),
        )
    done, exc = _rename_all(
        [(t, a.target) for a, t in zip(actions, temps, strict=True)],
        rename,
    )
    if exc is not None:
        return _rolled_back(
            exc,
            _failed_finalizing(actions, temps, done, exc, rename),
        )
    return RenameExecution(renamed=len(actions))
