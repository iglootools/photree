"""
Human-readable rendering of collection settings and check issues.

The core reports kinds and fields; this module turns them into messages.
Formatters return unindented lines, the caller indents.
"""

from collections.abc import Callable, Iterable
from pathlib import Path

from photree.album.id import (
    format_album_external_id,
    format_image_external_id,
    format_video_external_id,
)
from photree.album.naming import NamingIssueCode
from photree.album.output import format_naming_issue
from photree.collection.check import CollectionCheckIssue, CollectionIssueCode
from photree.collection.id import format_collection_external_id
from photree.collection.settings import SettingsError, SettingsErrorKind
from photree.collection.store.protocol import (
    COLLECTION_YAML,
    KIND_DIRS,
    CollectionKind,
    EraPeriod,
    MemberType,
    SelectionSubject,
)
from photree.common.fs import relative_path
from photree.foundation.layout import COLLECTIONS_DIR, PHOTREE_DIR
from photree.foundation.output import format_metadata_problem


def _metadata_problem(issue: CollectionCheckIssue) -> str:
    return (
        format_metadata_problem(issue.metadata_error)
        if issue.metadata_error is not None
        else "?"
    )


def format_unreadable_album(album_dir: Path, cwd: Path) -> str:
    """
    Return the warning for an album a collection check could not read.

    Two lines: the problem, and the command that shows why.
    """
    path = relative_path(album_dir, cwd)
    return (
        f"warning: cannot read the metadata of album {path}; members it holds "
        "may be reported as not found.\n"
        f"Run 'photree album check --album-dir \"{path}\"' to see why."
    )


_WITH_ARTICLE = {
    CollectionKind.EVENT: "an event",
    CollectionKind.ERA: "an era",
    CollectionKind.THEME: "a theme",
    CollectionKind.SELECTION: "a selection",
}

_MEMBERS_BY_KIND = {
    CollectionKind.EVENT: "albums and other events",
    CollectionKind.ERA: "albums and events",
    CollectionKind.THEME: "albums and events",
    CollectionKind.SELECTION: "images and videos",
}


def format_without_kind(collection_dir: Path, cwd: Path) -> str:
    """Return the message for a collection in no kind's directory, and its fix."""
    *others, last = (f"{COLLECTIONS_DIR}/{name}/" for name in KIND_DIRS.values())
    return (
        f"{relative_path(collection_dir, cwd)} is in no directory of a collection "
        f"kind.\nMove it into {', '.join(others)} or {last} of the gallery."
    )


def format_era_settings_command(collection_dir: Path, cwd: Path) -> str:
    """Return the command that sets the thread and the periods of an era."""
    return (
        "photree collection metadata set --collection-dir "
        f'"{relative_path(collection_dir, cwd)}" --thread <thread> --period <dates>'
    )


_SETTING_OPTIONS = {
    CollectionKind.ERA: ("--thread and --period", "eras"),
    CollectionKind.THEME: ("--activity and --suggestion-word", "themes"),
    CollectionKind.SELECTION: ("--of and --of-period", "selections"),
}


def format_settings_error(error: SettingsError) -> str:
    """Return why the settings given on the command line are refused."""
    match error.kind:
        case SettingsErrorKind.NO_METADATA:
            return (
                "the collection is not initialized: run 'photree collection init' first"
            )
        case SettingsErrorKind.WRONG_KIND if error.needed_kind in _SETTING_OPTIONS:
            options, kinds = _SETTING_OPTIONS[error.needed_kind]
            return (
                f"{options} are for {kinds}, which are in "
                f"{COLLECTIONS_DIR}/{KIND_DIRS[error.needed_kind]}/"
            )
        case SettingsErrorKind.WRONG_KIND:
            return "the collection has no settings to change"
        case SettingsErrorKind.INCOMPLETE_ERA:
            return "an era needs --thread and at least one --period"
        case SettingsErrorKind.INVALID_PERIOD:
            return (
                f"invalid period '{error.value}' (expected DATES or DATES - Title, "
                "such as 2024-07--2024-09, or 2024-07-- for one without an end)"
            )
        case SettingsErrorKind.OVERLAPPING_PERIODS:
            return f"the periods {error.value} overlap"
        case SettingsErrorKind.NOT_LISTED:
            return f"'{error.value}' cannot be removed: the theme does not have it"
        case SettingsErrorKind.EMPTY_FILTER_VALUE:
            return "--activity and --suggestion-word take some text"
        case SettingsErrorKind.SUBJECT_NOT_USABLE:
            return (
                f"a selection cannot be of '{error.value}': it is not an event, an "
                "era or a theme"
            )
        case SettingsErrorKind.UNKNOWN_PERIOD:
            return f"no period of the era has the title '{error.value}'"
        case SettingsErrorKind.PERIOD_WITHOUT_SUBJECT:
            return "--of-period needs --of, the era of the period"


def format_period(period: EraPeriod) -> str:
    """Return *period* as ``--period`` takes it: ``DATES`` or ``DATES - Title``."""
    return (
        f"{period.dates} - {period.title}" if period.title is not None else period.dates
    )


def format_subject(subject: SelectionSubject | None) -> str:
    """Return what a selection is of: the collection's external ID, and the period."""
    match subject:
        case None:
            return "(none)"
        case SelectionSubject(collection=collection_id, period=None):
            return _ID_FORMATTERS[MemberType.COLLECTION](collection_id)
        case SelectionSubject(collection=collection_id, period=period):
            return f"{_ID_FORMATTERS[MemberType.COLLECTION](collection_id)} - {period}"


def format_not_allowed(kind: CollectionKind | None, member: str) -> str:
    """Return why a collection of *kind* does not hold *member*."""
    return (
        f"{member} cannot be in it: {_WITH_ARTICLE[kind]} holds only "
        f"{_MEMBERS_BY_KIND[kind]}"
        if kind is not None
        else f"{member} cannot be in it"
    )


def _safe_fmt(fmt: Callable[[str], str]) -> Callable[[str], str]:
    def _inner(mid: str) -> str:
        try:
            return fmt(mid)
        except ValueError:
            return mid

    return _inner


# An ID that is not a valid UUID is shown as written rather than raising.
_ID_FORMATTERS: dict[MemberType, Callable[[str], str]] = {
    MemberType.ALBUM: _safe_fmt(format_album_external_id),
    MemberType.COLLECTION: _safe_fmt(format_collection_external_id),
    MemberType.IMAGE: _safe_fmt(format_image_external_id),
    MemberType.VIDEO: _safe_fmt(format_video_external_id),
}


def format_member(member_type: MemberType, member_id: str) -> str:
    """Return ``<type> <external ID>``, e.g. ``album album_3K8vJxNm2cYpR7qWz5FhG``."""
    return f"{member_type} {_ID_FORMATTERS[member_type](member_id)}"


def _issue_member(issue: CollectionCheckIssue) -> str:
    match (issue.member_type, issue.member_id):
        case (MemberType() as member_type, str() as member_id):
            return format_member(member_type, member_id)
        case _:
            return "member"


def format_collection_issue(issue: CollectionCheckIssue) -> str:
    """Return the one-line message for a collection check issue."""
    member = _issue_member(issue)
    match issue.code:
        case CollectionIssueCode.NAMING:
            return (
                f"name: {format_naming_issue(issue.naming_issue)}"
                if issue.naming_issue is not None
                else "name breaks the naming convention"
            )
        case CollectionIssueCode.NO_METADATA:
            return f"missing {PHOTREE_DIR}/{COLLECTION_YAML}"
        case CollectionIssueCode.INVALID_METADATA:
            return (
                f"invalid {PHOTREE_DIR}/{COLLECTION_YAML}: {_metadata_problem(issue)}"
            )
        case CollectionIssueCode.NO_KIND:
            return "in no directory of a collection kind"
        case CollectionIssueCode.MEMBER_NOT_ALLOWED:
            return format_not_allowed(issue.collection_kind, member)
        case (
            CollectionIssueCode.MISSING_ALBUM
            | CollectionIssueCode.MISSING_COLLECTION
            | CollectionIssueCode.MISSING_IMAGE
            | CollectionIssueCode.MISSING_VIDEO
        ):
            return f"{member} not found in gallery"
        case CollectionIssueCode.IN_ANOTHER_EVENT:
            return f"{member} is also in the event '{issue.other_event}'"
        case CollectionIssueCode.EVENT_DATE_DIFFERS:
            dated = (
                f"is dated {issue.event_date}"
                if issue.event_date is not None
                else "has no date"
            )
            return f"the event {dated}, but what it holds is from {issue.members_date}"
        case CollectionIssueCode.INCOMPLETE_ERA:
            return "the era has no thread or no period"
        case CollectionIssueCode.DATED_ERA:
            return "the name has a date: an era's dates are its periods"
        case CollectionIssueCode.ERA_OUT_OF_DATE:
            return "the era does not list what starts during its periods"
        case CollectionIssueCode.THEME_OUT_OF_DATE:
            return "the theme does not list what its filter matches"
        case CollectionIssueCode.MISSING_SUBJECT:
            return "the collection it is a selection of is not in the gallery"
        case CollectionIssueCode.MISSING_SUBJECT_PERIOD:
            return "the era it is a selection of has no period of that title"
        case CollectionIssueCode.MEMBERSHIP_CYCLE:
            return f"{member} contains this event back (membership cycle)"
        case CollectionIssueCode.PUBLIC_SELECTION_HAS_PRIVATE_MEDIA:
            return (
                f"{member} is from a private album, but the selection has no "
                "[private] tag"
            )


def format_issue_suggestions(
    issues: Iterable[CollectionCheckIssue],
    collection_dir: Path,
    cwd: Path,
) -> list[str]:
    """
    Return the commands that fix *issues*, one unindented line each, without repeats.

    Issue kinds no command fixes (a member missing from the gallery, a
    corrupt metadata file) suggest nothing.
    """
    path = relative_path(collection_dir, cwd)
    by_code = {
        CollectionIssueCode.NO_METADATA: (
            f"Run 'photree collection init --collection-dir \"{path}\"' "
            "to initialize the collection."
        ),
        CollectionIssueCode.NO_KIND: format_without_kind(collection_dir, cwd),
        CollectionIssueCode.IN_ANOTHER_EVENT: (
            "An album or an event is in one event at most: remove it from the "
            f"others' {PHOTREE_DIR}/{COLLECTION_YAML}."
        ),
        CollectionIssueCode.EVENT_DATE_DIFFERS: (
            "Run 'photree gallery refresh' to rename the event."
        ),
        CollectionIssueCode.INCOMPLETE_ERA: (
            f"Run '{format_era_settings_command(collection_dir, cwd)}' to set them."
        ),
        CollectionIssueCode.ERA_OUT_OF_DATE: (
            "Run 'photree gallery refresh' to update the era."
        ),
        CollectionIssueCode.THEME_OUT_OF_DATE: (
            "Run 'photree gallery refresh' to update the theme."
        ),
        **dict.fromkeys(
            (
                CollectionIssueCode.MISSING_SUBJECT,
                CollectionIssueCode.MISSING_SUBJECT_PERIOD,
            ),
            f'Run \'photree collection metadata set --collection-dir "{path}" '
            "--of <collection-dir>' to set what it is a selection of.",
        ),
    }
    normalize = (
        "Run 'photree gallery fix --normalize-names' to normalize every name in "
        "the gallery."
    )
    return list(
        dict.fromkeys(
            normalize if _is_not_normalized(i) else by_code[i.code]
            for i in issues
            if i.code in by_code or _is_not_normalized(i)
        ),
    )


def _is_not_normalized(issue: CollectionCheckIssue) -> bool:
    return (
        issue.naming_issue is not None
        and issue.naming_issue.code is NamingIssueCode.NOT_NORMALIZED
    )
