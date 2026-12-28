"""
Human-readable rendering of collection import errors and results.

The importer reports structured data (kinds + fields); this module turns it
into messages. Formatters return unindented lines — the caller indents.
"""

from collections.abc import Iterable
from pathlib import Path

from photree.collection.importer.import_members import (
    CollectionImportError,
    CollectionImportErrorKind,
    CollectionImportResult,
)
from photree.collection.importer.member_rules import (
    MemberRuleError,
    MemberRuleErrorKind,
)
from photree.collection.importer.resolve import (
    ResolutionError,
    ResolutionErrorKind,
    ResolutionWarning,
    ResolvedMembers,
)
from photree.collection.importer.selection import (
    SELECTION_CSV,
    SELECTION_DIR,
    SelectionError,
    SelectionErrorKind,
)
from photree.collection.output import (
    format_era_settings_command,
    format_filtered_theme,
    format_not_allowed,
    format_without_kind,
)
from photree.collection.store.protocol import ThemeFilter
from photree.common.fs import relative_path


def format_import_error(exc: CollectionImportError, cwd: Path) -> str:
    """Problem description plus a copy-pasteable suggestion."""
    path = relative_path(exc.collection_dir, cwd)
    match exc.kind:
        case CollectionImportErrorKind.NO_METADATA:
            return (
                f"No collection metadata found in {path}\n"
                f"Run 'photree collection init --collection-dir \"{path}\"' "
                "to initialize."
            )
        case CollectionImportErrorKind.NO_KIND:
            return format_without_kind(exc.collection_dir, cwd)
        case CollectionImportErrorKind.COMPUTED_MEMBERS:
            return (
                f"{path} is an era: it holds the albums and events that start "
                "during its periods\n"
                f"Run '{format_era_settings_command(exc.collection_dir, cwd)}' to "
                "change them."
            )
        case CollectionImportErrorKind.FILTERED_THEME:
            return format_filtered_theme(str(path), exc.theme_filter or ThemeFilter())
        case CollectionImportErrorKind.NO_SELECTION:
            return (
                f"No selection entries found in {path}: add files to "
                f"{SELECTION_DIR}/ or rows to {SELECTION_CSV}."
            )


def format_resolution_error(error: ResolutionError) -> str:
    """Return the one-line message for a selection entry that did not resolve."""
    match error.kind:
        case ResolutionErrorKind.NOT_FOUND:
            reason = "not found in gallery"
        case ResolutionErrorKind.AMBIGUOUS:
            hint = (
                " — provide a date hint to disambiguate"
                if error.date_hint_missing
                else ""
            )
            reason = (
                f"ambiguous: matches {error.match_count} items "
                f"({error.unique_count} unique){hint}"
            )
        case ResolutionErrorKind.DUPLICATE:
            reason = (
                f"duplicate: same item already referenced by '{error.duplicate_of}'"
            )
    dated = (
        f" (date {error.date_hint.isoformat()})" if error.date_hint is not None else ""
    )
    return f"[{error.entry}]{dated} {reason}"


def format_resolution_warning(warning: ResolutionWarning) -> str:
    """Return the one-line message for a date hint that misses its album's date."""
    return (
        f"warning: [{warning.entry}] date hint {warning.date_hint.isoformat()} "
        f"does not match album date {warning.album_date}"
    )


def format_selection_error(error: SelectionError, cwd: Path) -> str:
    """
    Return the one-line message for an unusable CSV or row.

    Located as ``csv_path:line``, or ``csv_path`` alone when the problem
    concerns the whole file.
    """
    path = relative_path(error.csv_path, cwd)
    location = f"{path}:{error.line}" if error.line is not None else str(path)
    match error.kind:
        case SelectionErrorKind.INVALID_DATE:
            return (
                f"{location}: [{error.entry}] invalid date '{error.value}' "
                "(expected YYYY-MM-DD, YYYY-MM-DDTHH:MM:SS, "
                "or YYYY-MM-DDTHH:MM:SS±HHMM)"
            )
        case SelectionErrorKind.MISSING_ENTRY_COLUMN:
            return (
                f"{location}: no 'entry' column in header '{error.value}' "
                "(expected a header row: entry,date)"
            )
        case SelectionErrorKind.NOT_UTF8:
            return f"{location}: not UTF-8 text (save it as CSV UTF-8)"
        case SelectionErrorKind.MALFORMED_CSV:
            return f"{location}: malformed CSV ({error.value})"


def format_member_rule_error(error: MemberRuleError) -> str:
    """Return the one-line message for an entry the collection must not hold."""
    match error.kind:
        case MemberRuleErrorKind.NOT_ALLOWED:
            reason = format_not_allowed(error.collection_kind, error.member_type)
        case MemberRuleErrorKind.IN_ANOTHER_EVENT:
            reason = (
                f"already in the event '{error.other_event}': an album or an "
                "event is in one event at most"
            )
        case MemberRuleErrorKind.MEMBERSHIP_CYCLE:
            reason = "membership cycle: this event would contain itself through it"
        case MemberRuleErrorKind.PRIVATE_MEDIA:
            reason = (
                f"{error.member_type} from a private album: a selection without "
                "the [private] tag cannot hold it"
            )
    dated = (
        f" (date {error.date_hint.isoformat()})" if error.date_hint is not None else ""
    )
    return f"[{error.entry}]{dated} {reason}"


def format_result_errors(result: CollectionImportResult, cwd: Path) -> list[str]:
    """Every reason the import failed, one unindented line each."""
    return [
        *(format_selection_error(e, cwd) for e in result.selection_errors),
        *(format_resolution_error(e) for e in result.errors),
        *(format_member_rule_error(e) for e in result.member_errors),
    ]


def format_member_counts(members: ResolvedMembers) -> list[str]:
    """Non-zero member counts, one unindented line each."""
    return [
        f"{label}: {len(ids)}"
        for label, ids in (
            ("albums", members.albums),
            ("collections", members.collections),
            ("images", members.images),
            ("videos", members.videos),
        )
        if ids
    ]


def format_unreadable_warnings(
    unreadable_albums: Iterable[Path],
    unreadable_collections: Iterable[Path],
    cwd: Path,
) -> list[str]:
    """
    Return a warning for each album and collection the gallery scan could not read.

    Each is two unindented lines: the problem, and the command that shows why.
    """
    return [
        *(
            f"warning: cannot read the metadata of album {path}; entries it "
            "holds may be reported as not found.\n"
            f"Run 'photree album check --album-dir \"{path}\"' to see why."
            for path in (relative_path(d, cwd) for d in unreadable_albums)
        ),
        *(
            f"warning: cannot read the metadata of collection {path}; an entry "
            "naming it may be reported as not found.\n"
            f"Run 'photree collection check --collection-dir \"{path}\"' to see why."
            for path in (relative_path(d, cwd) for d in unreadable_collections)
        ),
    ]
