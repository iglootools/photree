"""
Text rendering for ``gallery refresh`` results.

Formatters return unindented lines; callers indent them. Paths are rendered
relative to the working directory, and every error carries a copy-pasteable
next step.
"""

from pathlib import Path

from photree.album.batch.output import format_duplicate_ids_report
from photree.album.naming import MAX_NAME_BYTES, NamingIssue, NamingIssueCode
from photree.album.output import format_naming_issue
from photree.clihelpers.resolution import format_gallery_flag
from photree.collection.id import format_collection_external_id
from photree.collection.output import (
    format_era_settings_command,
    format_member,
    format_without_category,
    format_without_kind,
)
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
    CollectionRefreshResult,
)
from photree.common.fs import relative_path
from photree.common.output.formatting import indent
from photree.common.output.fs import format_os_error
from photree.foundation.output import format_metadata_problem
from photree.gallery.browsable.refresh import (
    BrowsableRefreshError,
    BrowsableRefreshErrorKind,
    DanglingMember,
)


def _cause(cause: OSError | None) -> str:
    return format_os_error(cause) if cause is not None else "unknown error"


def _path(path: Path | None, cwd: Path) -> str:
    return str(relative_path(path, cwd)) if path is not None else "?"


def _album_check(path: Path | None, cwd: Path) -> str:
    return f"'photree album check --album-dir \"{_path(path, cwd)}\"'"


def _collection_check(path: Path | None, cwd: Path, gallery_dir: Path) -> str:
    flag = format_gallery_flag(gallery_dir, cwd)
    return f"'photree collection check --dir \"{_path(path, cwd)}\"{flag}'"


def _era_settings(path: Path | None, cwd: Path) -> str:
    return f"'{format_era_settings_command(path or cwd, cwd)}'"


def _gallery_command(command: str, cwd: Path, gallery_dir: Path) -> str:
    """Return ``'photree gallery <command>'``, naming the gallery when cwd does not."""
    return f"'photree gallery {command}{format_gallery_flag(gallery_dir, cwd)}'"


def _normalize_hint(
    issues: tuple[NamingIssue, ...],
    cwd: Path,
    gallery_dir: Path,
) -> list[str]:
    """Return the line naming the command that normalizes names, if one would help."""
    command = _gallery_command("fix --normalize-names", cwd, gallery_dir)
    return (
        [f"Run {command} to normalize every name in the gallery."]
        if any(i.code is NamingIssueCode.NOT_NORMALIZED for i in issues)
        else []
    )


def format_collection_refresh_error(
    err: CollectionRefreshError,
    cwd: Path,
    gallery_dir: Path,
) -> str:
    """
    Describe one collection refresh error and how to resolve it.

    Suggested gallery commands name *gallery_dir* unless *cwd* is inside it.
    """
    refresh = _gallery_command("refresh", cwd, gallery_dir)
    match err.kind:
        case CollectionRefreshErrorKind.ALBUM_NAMING:
            return "\n".join(
                [
                    f"album {_path(err.path, cwd)}: name breaks the naming convention",
                    *(
                        indent(format_naming_issue(issue))
                        for issue in err.naming_issues
                    ),
                    *_normalize_hint(err.naming_issues, cwd, gallery_dir),
                    f"Rename the album; run {_album_check(err.path, cwd)} for details.",
                ],
            )
        case CollectionRefreshErrorKind.ALBUM_MISSING_METADATA:
            return (
                f"album {_path(err.path, cwd)}: album metadata cannot be read\n"
                f"Run {_album_check(err.path, cwd)} to investigate."
            )
        case CollectionRefreshErrorKind.ALBUM_UNREADABLE_CURATED:
            return (
                f"album {_path(err.path, cwd)}: its .photree/curated/metadata.yaml "
                "cannot be read, or has an unknown kind\n"
                f"Correct it by hand, then run {refresh}."
            )
        case CollectionRefreshErrorKind.COLLECTION_NAMING:
            return "\n".join(
                [
                    (
                        f"collection {_path(err.path, cwd)}: name breaks the "
                        "naming convention"
                    ),
                    *(
                        indent(format_naming_issue(issue))
                        for issue in err.naming_issues
                    ),
                    *_normalize_hint(err.naming_issues, cwd, gallery_dir),
                    (
                        "Rename the collection; run "
                        f"{_collection_check(err.path, cwd, gallery_dir)} for details."
                    ),
                ],
            )
        case CollectionRefreshErrorKind.COLLECTION_UNREADABLE_METADATA:
            return (
                f"collection {_path(err.path, cwd)}: collection metadata cannot "
                f"be read\nRun {_collection_check(err.path, cwd, gallery_dir)} to "
                "investigate."
            )
        case CollectionRefreshErrorKind.COLLECTION_WITHOUT_KIND:
            return (
                f"{format_without_kind(err.path or gallery_dir, cwd)}\n"
                f"Then run {refresh}."
            )
        case CollectionRefreshErrorKind.THEME_WITHOUT_CATEGORY:
            return (
                f"{format_without_category(err.path or gallery_dir, cwd)}\n"
                f"Then run {refresh}."
            )
        case CollectionRefreshErrorKind.DATE_COLLISION:
            return (
                f"date collision on {err.name}: {', '.join(err.album_names)}\n"
                "Add part numbers to disambiguate; run "
                f"{_gallery_command('check', cwd, gallery_dir)} for the full report."
            )
        case CollectionRefreshErrorKind.IN_SEVERAL_EVENTS:
            return "\n".join(
                [
                    f"{_path(err.path, cwd)} is in several events:",
                    *(indent(_path(event, cwd)) for event in err.events),
                    (
                        "An album or an event is in one event at most: remove it "
                        "from the .photree/collection.yaml of the others, then run "
                        f"{refresh}."
                    ),
                ],
            )
        case CollectionRefreshErrorKind.EVENT_CYCLE:
            return (
                f"event {_path(err.path, cwd)} contains itself through the events "
                f"it lists\nRun {_collection_check(err.path, cwd, gallery_dir)} to "
                "investigate."
            )
        case CollectionRefreshErrorKind.DATED_NAME_TOO_LONG:
            return (
                f"{_path(err.path, cwd)}: with its dates, the name would be over "
                f"{MAX_NAME_BYTES} bytes\n"
                f"Shorten its title, then run {refresh}."
            )
        case CollectionRefreshErrorKind.INCOMPLETE_ERA:
            return (
                f"era {_path(err.path, cwd)}: its metadata has no thread or no "
                f"period\nRun {_era_settings(err.path, cwd)} to set them, then run "
                f"{refresh}."
            )
        case (
            CollectionRefreshErrorKind.UNREADABLE_REGIONS
            | CollectionRefreshErrorKind.UNREADABLE_GROUPS
        ):
            problem = (
                format_metadata_problem(err.metadata_error)
                if err.metadata_error is not None
                else "it cannot be read"
            )
            return (
                f"{_path(err.path, cwd)}: {problem}\n"
                f"Correct it by hand, then run {refresh}."
            )
        case CollectionRefreshErrorKind.UNKNOWN_REGION:
            regions = _gallery_command("list-regions", cwd, gallery_dir)
            return (
                f"theme {_path(err.path, cwd)}: looks for the region '{err.name}', "
                "which the gallery does not have\n"
                f"Run {regions} to see those it has. Correct the theme, or add the "
                f"region, then run {refresh}."
            )
        case CollectionRefreshErrorKind.UNKNOWN_ERA:
            return (
                f"theme {_path(err.path, cwd)}: looks at the era of the ID "
                f"'{err.name}', which the gallery does not have\n"
                "Put the era back, or correct .photree/collection.yaml in the theme "
                f"by hand, then run {refresh}."
            )
        case CollectionRefreshErrorKind.UNKNOWN_GROUP:
            return (
                f"theme {_path(err.path, cwd)}: looks for the group of people "
                f"'{err.name}', which the gallery does not have\n"
                f"Run {_gallery_command('people group list', cwd, gallery_dir)} to "
                "see those it has. Correct the theme, or the name of the group, then "
                f"run {refresh}."
            )
        case CollectionRefreshErrorKind.EVENT_NOT_REMOVED:
            return (
                f"cannot remove {_path(err.path, cwd)}: {_cause(err.cause)}\n"
                f"Fix the cause, then run {refresh}."
            )
        case CollectionRefreshErrorKind.CATEGORY_NOT_CREATED:
            return (
                f"cannot create {_path(err.path, cwd)}: {_cause(err.cause)}\n"
                f"Fix the cause, then run {refresh}."
            )
        case CollectionRefreshErrorKind.MEMBERS_NOT_WRITTEN:
            return (
                f"cannot write the members of {_path(err.path, cwd)}: "
                f"{_cause(err.cause)}\n"
                f"Fix the cause, then run {refresh}."
            )
        case CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS if err.path is None:
            return (
                f"cannot create the event {_path(err.target, cwd)}: something is "
                f"there\nMove it elsewhere, then run {refresh}."
            )
        case CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS:
            return (
                f"cannot rename {_path(err.path, cwd)}: {_path(err.target, cwd)} "
                "is already taken\n"
                f"Rename one of the two, then run {refresh}."
            )
        case CollectionRefreshErrorKind.COLLECTION_MOVE_FAILED:
            failure = (
                f"cannot rename {_path(err.path, cwd)} to "
                f"{_path(err.target, cwd)}: {_cause(err.cause)}"
            )
            fix = (
                "Fix the cause, rename each directory listed back to where it "
                "belongs, then run 'photree gallery refresh'."
            )
            return "\n".join(
                [
                    failure,
                    *(
                        indent(
                            f"not moved back: {_path(left, cwd)} -> {_path(home, cwd)}",
                        )
                        for left, home in err.stranded
                    ),
                    fix,
                ],
            )


_SHOWN_EVENTS = 5
"""How many of the new or removed events are named: the first refresh makes many."""


def _event_changes(verb: str, names: tuple[str, ...]) -> list[str]:
    shown = names if len(names) <= _SHOWN_EVENTS else ()
    return [
        *(f"{verb} event: {name}" for name in shown),
        *([f"{verb} events of one album: {len(names)}"] if names and not shown else []),
    ]


def format_collection_changes(result: CollectionRefreshResult) -> list[str]:
    """One line per collection change (unindented)."""
    return [
        *(f"renamed: {old} -> {new}" for old, new in result.renamed),
        *(f"updated: {name}" for name in result.updated),
        *_event_changes("new", result.created_events),
        *_event_changes("removed", result.removed_events),
        *(
            [f"new theme categories: {', '.join(result.created)}"]
            if result.created
            else []
        ),
    ] or ["no changes"]


def format_browsable_error(
    err: BrowsableRefreshError,
    cwd: Path,
    gallery_dir: Path,
) -> str:
    """
    Describe one browsable refresh error and how to resolve it.

    Suggested gallery commands name *gallery_dir* unless *cwd* is inside it.
    """
    refresh = _gallery_command("refresh", cwd, gallery_dir)
    match err.kind:
        case BrowsableRefreshErrorKind.REGULAR_FILE:
            return (
                f"browsable/ contains a regular file: {_path(err.path, cwd)}\n"
                "Expected only directories and symlinks. Remove the file (or "
                f"browsable/), then run {refresh}."
            )
        case BrowsableRefreshErrorKind.ALBUM_MISSING_METADATA:
            return (
                f"album {_path(err.path, cwd)}: album metadata cannot be read\n"
                f"Run {_album_check(err.path, cwd)} to investigate."
            )
        case BrowsableRefreshErrorKind.ALBUM_UNPARSEABLE_NAME:
            return (
                f"album {_path(err.path, cwd)}: name has no parseable date\n"
                f"Rename the album; run {_album_check(err.path, cwd)} for details."
            )
        case BrowsableRefreshErrorKind.COLLECTION_UNREADABLE_METADATA:
            return (
                f"collection {_path(err.path, cwd)}: collection metadata cannot "
                f"be read\nRun {_collection_check(err.path, cwd, gallery_dir)} to "
                "investigate."
            )
        case BrowsableRefreshErrorKind.DUPLICATE_ALBUM_ID:
            return (
                format_duplicate_ids_report(
                    {err.album_id: err.albums} if err.album_id is not None else {},
                    cwd,
                )
                + f"\nThen run {refresh}."
            )
        case BrowsableRefreshErrorKind.DUPLICATE_COLLECTION_ID:
            return _format_duplicate_collection_id(err, cwd, refresh)
        case BrowsableRefreshErrorKind.UNREADABLE_PEOPLE:
            return (
                f"{_path(err.path, cwd)}: the people cannot be read\n"
                f"Run {_gallery_command('check', cwd, gallery_dir)} to see why."
            )
        case BrowsableRefreshErrorKind.CYCLE:
            collection_id = (
                format_collection_external_id(err.collection_id)
                if err.collection_id is not None
                else "?"
            )
            return (
                f"cycle detected: collection {_path(err.path, cwd)} "
                f"({collection_id}) contains itself through its members\n"
                f"Run {_collection_check(err.path, cwd, gallery_dir)} to "
                "investigate."
            )
        case BrowsableRefreshErrorKind.FILESYSTEM_ERROR:
            return (
                f"cannot write {_path(err.path, cwd)}: {_cause(err.cause)}\n"
                "browsable/ is left incomplete. Fix the cause, then run "
                f"{refresh}."
            )
        case BrowsableRefreshErrorKind.LINK_COLLISION:
            return "\n".join(
                [
                    (
                        f"browsable link {_path(err.path, cwd)} would point to "
                        "more than one target:"
                    ),
                    *(indent(_path(target, cwd)) for target in err.targets),
                    (
                        "Two albums or collections share a name there: rename "
                        f"one of them, then run {refresh}."
                    ),
                ],
            )


def _format_duplicate_collection_id(
    err: BrowsableRefreshError,
    cwd: Path,
    refresh: str,
) -> str:
    collection_id = (
        format_collection_external_id(err.collection_id)
        if err.collection_id is not None
        else "?"
    )
    return "\n".join(
        [
            "Duplicate collection IDs found:",
            indent(f"{collection_id}:"),
            *(indent(_path(p, cwd), 2) for p in err.collections),
            (
                "A copied collection directory keeps its original's ID: keep "
                f"one of them and remove the others, then run {refresh}."
            ),
        ],
    )


def format_dangling_members(
    members: tuple[DanglingMember, ...],
    cwd: Path,
    gallery_dir: Path,
) -> str:
    """Report collection members that resolve to nothing (skipped when rendering)."""
    collections = list(dict.fromkeys(m.collection_path for m in members))
    return "\n".join(
        [
            f"{len(members)} collection member(s) not found in the gallery (skipped):",
            *(
                indent(
                    f"{_path(m.collection_path, cwd)}: "
                    f"{format_member(m.kind, m.member_id)}",
                )
                for m in members
            ),
            "To investigate, run:",
            *(indent(_collection_check(c, cwd, gallery_dir)) for c in collections),
        ],
    )
