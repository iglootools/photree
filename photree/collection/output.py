"""
Human-readable rendering of collection settings and check issues.

The core reports kinds and fields; this module turns them into messages.
Formatters return unindented lines, the caller indents.
"""

from collections.abc import Iterable, Sequence
from pathlib import Path

from photree.album.id import (
    ALBUM_ID_PREFIX,
    IMAGE_ID_PREFIX,
    VIDEO_ID_PREFIX,
    format_id_or_raw,
)
from photree.album.naming import NamingIssueCode
from photree.album.output import format_naming_issue
from photree.collection.check import CollectionCheckIssue, CollectionIssueCode
from photree.collection.id import COLLECTION_ID_PREFIX, format_collection_external_id
from photree.collection.settings import (
    ACTIVITY_KINDS,
    ERA_KINDS,
    SUBJECT_KINDS,
    THEME_KINDS,
    SettingsError,
    SettingsErrorKind,
)
from photree.collection.store.protocol import (
    CATEGORY_DIRS,
    COLLECTION_YAML,
    KIND_DIRS,
    CollectionKind,
    CollectionMetadata,
    EraPeriod,
    MemberId,
    MemberType,
    SelectionSubject,
    ThemeFilter,
)
from photree.common.fs import relative_path
from photree.foundation.ids import CollectionId
from photree.foundation.layout import COLLECTIONS_DIR, PHOTREE_DIR, THEMES_DIR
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
    CollectionKind.THEME: "what its filter matches",
    CollectionKind.SELECTION: "images, videos, albums and events",
}


def format_without_kind(collection_dir: Path, cwd: Path) -> str:
    """Return the message for a collection in no kind's directory, and its fix."""
    *others, last = (f"{COLLECTIONS_DIR}/{name}/" for name in KIND_DIRS.values())
    return (
        f"{relative_path(collection_dir, cwd)} is in no directory of a collection "
        f"kind.\nMove it into {', '.join(others)} or {last} of the gallery."
    )


def format_without_category(theme_dir: Path, cwd: Path) -> str:
    """Return the message for a theme in no category's directory, and its fix."""
    *others, last = CATEGORY_DIRS.values()
    return (
        f"{relative_path(theme_dir, cwd)} is in no directory of a theme category.\n"
        f"Move it into one of those of {COLLECTIONS_DIR}/{THEMES_DIR}/ in the "
        f"gallery: {', '.join(others)} or {last}."
    )


def format_era_settings_command(collection_dir: Path, cwd: Path) -> str:
    """Return the command that sets the thread and the periods of an era."""
    return (
        "photree collection metadata set --collection-dir "
        f'"{relative_path(collection_dir, cwd)}" --thread <thread> --period <dates>'
    )


_SETTING_OPTIONS = {
    ERA_KINDS: "--thread and --period are for eras",
    ACTIVITY_KINDS: "--activity is for events and themes",
    THEME_KINDS: (
        "--region, --era, --people-at-least, --group and --suggestion-word are for "
        "themes"
    ),
    SUBJECT_KINDS: "--of and --of-period are for selections",
}


def _dirs_of(kinds: frozenset[CollectionKind]) -> str:
    return " or ".join(
        f"{COLLECTIONS_DIR}/{KIND_DIRS[kind]}/" for kind in sorted(kinds)
    )


def format_settings_error(error: SettingsError) -> str:
    """Return why the settings given on the command line are refused."""
    match error.kind:
        case SettingsErrorKind.NO_METADATA:
            return (
                "the collection is not initialized: run 'photree collection init' first"
            )
        case SettingsErrorKind.WRONG_KIND if error.needed_kinds in _SETTING_OPTIONS:
            return (
                f"{_SETTING_OPTIONS[error.needed_kinds]}, which are in "
                f"{_dirs_of(error.needed_kinds)}"
            )
        case SettingsErrorKind.WRONG_KIND:
            return "the collection has no settings to change"
        case SettingsErrorKind.INCOMPLETE_ERA:
            return "an era needs --thread and at least one --period"
        case SettingsErrorKind.INVALID_PERIOD:
            return (
                f"invalid period '{error.value}' (expected DATES or DATES - Title, "
                "such as 2024-07--2024-09, or 2024-07-- for one without an end; the "
                "title names a directory, so it cannot hold a / or a :, nor end with "
                "a dot)"
            )
        case SettingsErrorKind.OVERLAPPING_PERIODS:
            return f"the periods {error.value} overlap"
        case SettingsErrorKind.NOT_LISTED:
            return f"'{error.value}' cannot be removed: it is not there"
        case SettingsErrorKind.EMPTY_FILTER_VALUE:
            return "--activity, --region and --suggestion-word take some text"
        case SettingsErrorKind.THEME_WITHOUT_FILTER:
            return (
                "a theme needs something to look for: --activity, --region, "
                "--people-at-least or --group. To pick albums by hand, make a "
                "selection"
            )
        case SettingsErrorKind.AND_ALONE:
            return "--and-activity needs an activity the theme looks for: --activity"
        case SettingsErrorKind.NARROWING_ALONE:
            return (
                "--exclude-activity, --era and --exclude-era need something that the "
                "theme looks for: --activity, --region, --people-at-least or --group"
            )
        case SettingsErrorKind.GROUP_COUNT_ALONE:
            return "--group-people-at-least needs the groups to count: --group"
        case SettingsErrorKind.NOT_AN_ERA:
            return f"'{error.value}' is not an era of the gallery"
        case SettingsErrorKind.SUBJECT_NOT_USABLE:
            return (
                f"a selection cannot be of '{error.value}': it is not an event, an "
                "era or a theme"
            )
        case SettingsErrorKind.UNKNOWN_PERIOD:
            return f"no period of the era has the title '{error.value}'"
        case SettingsErrorKind.PERIOD_WITHOUT_SUBJECT:
            return "--of-period needs --of, the era of the period"


def format_theme_filter(theme_filter: ThemeFilter) -> str:
    """Return what a theme looks for: ``the activity a or b, in the region c``."""
    people = theme_filter.people_at_least
    return ", ".join(
        [
            *(
                f"{what} {' or '.join(values)}"
                for what, values in (
                    ("the activity", theme_filter.activities),
                    ("and the activity", theme_filter.and_activities),
                    ("in the region", theme_filter.regions),
                    ("without the activity", theme_filter.excluded_activities),
                    ("during the era", format_era_ids(theme_filter.eras)),
                    ("outside the era", format_era_ids(theme_filter.excluded_eras)),
                )
                if values
            ),
            *([f"at least {people} people"] if people is not None else []),
            *(
                [
                    (
                        f"at least {theme_filter.group_people_at_least or 1} of the "
                        f"group {' or '.join(theme_filter.groups)}"
                    ),
                ]
                if theme_filter.groups
                else []
            ),
        ],
    )


def format_theme_import(theme: str, theme_filter: ThemeFilter | None) -> str:
    """Return why nothing is added by hand to *theme*, and what to do instead."""
    looked_for = (
        f": {format_theme_filter(theme_filter)}" if theme_filter is not None else ""
    )
    return (
        f"{theme} is a theme: it holds what its filter matches{looked_for}\n"
        "Correct the activities or the location in the album's .photree/curated/, or "
        "the activities of the event with 'photree collection metadata set "
        "--add-activity'. To pick albums by hand, import them into a selection."
    )


def format_period(period: EraPeriod) -> str:
    """Return *period* as ``--period`` takes it: ``DATES`` or ``DATES - Title``."""
    return (
        f"{period.dates} - {period.title}" if period.title is not None else period.dates
    )


def format_era_ids(eras: Sequence[CollectionId]) -> list[str]:
    """Return the external ID of each of *eras*."""
    return [format_collection_external_id(era_id) for era_id in eras]


def format_subject(subject: SelectionSubject | None) -> str:
    """Return what a selection is of: the collection's external ID, and the period."""
    match subject:
        case None:
            return "(none)"
        case SelectionSubject(collection=collection_id, period=None):
            return format_collection_external_id(collection_id)
        case SelectionSubject(collection=collection_id, period=period):
            return f"{format_collection_external_id(collection_id)} - {period}"


def format_not_allowed(kind: CollectionKind | None, member: str) -> str:
    """Return why a collection of *kind* does not hold *member*."""
    return (
        f"{member} cannot be in it: {_WITH_ARTICLE[kind]} holds only "
        f"{_MEMBERS_BY_KIND[kind]}"
        if kind is not None
        else f"{member} cannot be in it"
    )


_ID_PREFIXES = {
    MemberType.ALBUM: ALBUM_ID_PREFIX,
    MemberType.COLLECTION: COLLECTION_ID_PREFIX,
    MemberType.IMAGE: IMAGE_ID_PREFIX,
    MemberType.VIDEO: VIDEO_ID_PREFIX,
}


def format_member(member_type: MemberType, member_id: MemberId) -> str:
    """
    Return ``<type> <external ID>``, e.g. ``album album_3K8vJxNm2cYpR7qWz5FhG``.

    An ID that is not a valid UUID is shown as it is written.
    """
    return f"{member_type} {format_id_or_raw(_ID_PREFIXES[member_type], member_id)}"


def _issue_member(issue: CollectionCheckIssue) -> str:
    match (issue.member_type, issue.member_id):
        case (MemberType() as member_type, str() as member_id):
            return format_member(member_type, member_id)
        case _:
            return "member"


def _dated(name_date: str | None) -> str:
    return f"is dated {name_date}" if name_date is not None else "has no date"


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
        case CollectionIssueCode.INVALID_ID:
            return f"id: {issue.invalid_id} is not a valid ID"
        case CollectionIssueCode.INVALID_MEMBER_ID:
            return f"{member} is not a valid ID"
        case CollectionIssueCode.NO_KIND:
            return "in no directory of a collection kind"
        case CollectionIssueCode.NO_CATEGORY:
            return "in no directory of a theme category"
        case CollectionIssueCode.THEME_NAME_TAKEN:
            return f"another theme has the same name: {issue.other_theme}"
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
            return (
                f"the event {_dated(issue.name_date)}, but what it holds is from "
                f"{issue.expected_date}"
            )
        case CollectionIssueCode.ERA_DATE_DIFFERS:
            return (
                f"the era {_dated(issue.name_date)}, but its periods are from "
                f"{issue.expected_date}"
            )
        case CollectionIssueCode.INCOMPLETE_ERA:
            return "the era has no thread or no period"
        case CollectionIssueCode.ERA_OUT_OF_DATE:
            return "the era does not list what starts during its periods"
        case CollectionIssueCode.THEME_OUT_OF_DATE:
            return "the theme does not list what its filter matches"
        case CollectionIssueCode.THEME_WITHOUT_FILTER:
            return "the theme has no filter, so nothing fills it"
        case CollectionIssueCode.UNKNOWN_REGION:
            return (
                f"the theme looks for the region '{issue.region}', which is not in "
                "the gallery's .photree/curated/regions.geojson"
            )
        case CollectionIssueCode.UNKNOWN_ERA:
            return f"the theme looks at the era '{issue.era}', which is not there"
        case CollectionIssueCode.UNKNOWN_GROUP:
            return (
                f"the theme looks for the group of people '{issue.group}', which is "
                "not in the gallery's .photree/curated/people-groups.yaml"
            )
        case CollectionIssueCode.MISSING_SUBJECT:
            return "the collection it is a selection of is not in the gallery"
        case CollectionIssueCode.MISSING_SUBJECT_PERIOD:
            return "the era it is a selection of has no period of that title"
        case CollectionIssueCode.MEMBERSHIP_CYCLE:
            return f"{member} contains this event back (membership cycle)"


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
        CollectionIssueCode.NO_CATEGORY: format_without_category(collection_dir, cwd),
        CollectionIssueCode.THEME_NAME_TAKEN: "Rename one of the two themes.",
        CollectionIssueCode.IN_ANOTHER_EVENT: (
            "An album or an event is in one event at most: remove it from the "
            f"others' {PHOTREE_DIR}/{COLLECTION_YAML}."
        ),
        CollectionIssueCode.EVENT_DATE_DIFFERS: (
            "Run 'photree gallery refresh' to rename the event."
        ),
        CollectionIssueCode.ERA_DATE_DIFFERS: (
            "Run 'photree gallery refresh' to rename the era."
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
        CollectionIssueCode.THEME_WITHOUT_FILTER: (
            f'Run \'photree collection metadata set --collection-dir "{path}" '
            "--activity <activity>' to say what it looks for."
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


def format_member_origin(
    kind: CollectionKind | None,
    metadata: CollectionMetadata,
) -> str:
    """Say who decides what the collection holds: nothing, when it has no kind."""
    match kind:
        case None:
            return ""
        case CollectionKind.ERA | CollectionKind.THEME:
            return "query"
        case _:
            return "follows its album" if metadata.follows_its_album else "curated"
