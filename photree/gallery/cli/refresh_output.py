"""
Text rendering for ``gallery refresh`` results.

Formatters return unindented lines; callers indent them. Paths are rendered
relative to the working directory, and every error carries a copy-pasteable
next step.
"""

from pathlib import Path

from photree.album.id import (
    format_album_external_id,
    format_image_external_id,
    format_video_external_id,
)
from photree.album.naming import MAX_NAME_BYTES
from photree.album.output import format_naming_issue
from photree.albums.output import format_duplicate_ids_report, format_stranded_album
from photree.clihelpers.resolution import format_gallery_flag
from photree.collection.id import format_collection_external_id
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
    CollectionRefreshResult,
)
from photree.common.fs import relative_path
from photree.common.output.formatting import indent
from photree.common.output.fs import format_os_error
from photree.gallery.browsable_refresh import (
    BrowsableRefreshError,
    BrowsableRefreshErrorKind,
    DanglingMember,
    DanglingMemberKind,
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


def _gallery_command(command: str, cwd: Path, gallery_dir: Path) -> str:
    """Return ``'photree gallery <command>'``, naming the gallery when cwd does not."""
    return f"'photree gallery {command}{format_gallery_flag(gallery_dir, cwd)}'"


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
                    f"Rename the album; run {_album_check(err.path, cwd)} for details.",
                ],
            )
        case CollectionRefreshErrorKind.ALBUM_MISSING_METADATA:
            return (
                f"album {_path(err.path, cwd)}: album metadata cannot be read\n"
                f"Run {_album_check(err.path, cwd)} to investigate."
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
        case CollectionRefreshErrorKind.DATE_COLLISION:
            return (
                f"date collision on {err.name}: {', '.join(err.album_names)}\n"
                "Add part numbers to disambiguate; run "
                f"{_gallery_command('check', cwd, gallery_dir)} for the full report."
            )
        case CollectionRefreshErrorKind.ALBUM_RENAME_CONFLICT:
            return (
                f"album {_path(err.path, cwd)}: cannot sync its title, "
                f"{_path(err.target, cwd)} is already taken\n"
                f"Rename one of the two albums, then run {refresh}."
            )
        case CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS:
            source = (
                f"cannot rename {_path(err.path, cwd)}"
                if err.path is not None
                else "cannot create implicit collection"
            )
            return (
                f"{source}: {_path(err.target, cwd)} already exists\n"
                f"Move the existing directory away, then run {refresh}."
            )
        case CollectionRefreshErrorKind.FILESYSTEM_ERROR:
            paths = " -> ".join(
                _path(p, cwd) for p in (err.path, err.target) if p is not None
            )
            return (
                f"cannot write {paths or '?'}: {_cause(err.cause)}\n"
                "The changes listed above were applied. Fix the cause, then run "
                f"{refresh}."
            )
        case CollectionRefreshErrorKind.SERIES_NAME_CONFLICT:
            return (
                f"implicit collection '{err.name}' is claimed by two separate "
                "runs of the same series on the same dates\n"
                f"Give the runs distinct series names, then run {refresh}."
            )
        case CollectionRefreshErrorKind.SERIES_NAME_TOO_LONG:
            list_csv = _gallery_command(
                "list-albums --output csv --file albums.csv",
                cwd,
                gallery_dir,
            )
            rename = _gallery_command("rename-from-csv albums.csv", cwd, gallery_dir)
            return "\n".join(
                [
                    (
                        f"series '{err.name}': its implicit collection name (the "
                        "albums' date range plus the series) would be over "
                        f"{MAX_NAME_BYTES} bytes, in albums:"
                    ),
                    *(indent(name) for name in err.album_names),
                    (
                        "Shorten the series in these albums' names, e.g. edit the "
                        f"series column of {list_csv} and apply it with {rename}, "
                        f"then run {refresh}."
                    ),
                ],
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
        case CollectionRefreshErrorKind.STRANDED_COLLECTION_MOVE:
            return (
                f"collection {_path(err.path, cwd)} was left in the staging "
                "area by an interrupted refresh\n"
                f"Rename it back to {_path(err.target, cwd)}, then run "
                "'photree gallery refresh'."
            )
        case CollectionRefreshErrorKind.STRANDED_ALBUM:
            stranded = (
                format_stranded_album(err.stranded_album, cwd)
                if err.stranded_album is not None
                else f"album {_path(err.path, cwd)} is in the staging area"
            )
            return f"{stranded} Then run {refresh}."


def format_collection_changes(result: CollectionRefreshResult) -> list[str]:
    """One line per collection change (unindented), plus the album renames."""
    changes = [
        *(f"created: {name}" for name in result.created),
        *(f"updated: {name}" for name in result.updated),
        *(f"renamed: {old} -> {new}" for old, new in result.renamed),
        *(
            f"deleted: {name}"
            + (
                " (directory kept: it holds other files)"
                if name in result.kept_directories
                else ""
            )
            for name in result.deleted
        ),
    ]
    renames = [f"{old} -> {new}" for old, new in result.album_renames]
    return [
        *(changes or ([] if renames else ["no changes"])),
        *(["", "Album title sync:", *renames] if renames else []),
    ]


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
                format_duplicate_ids_report({err.album_id or "?": err.albums}, cwd)
                + f"\nThen run {refresh}."
            )
        case BrowsableRefreshErrorKind.DUPLICATE_COLLECTION_ID:
            return _format_duplicate_collection_id(err, cwd, refresh)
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


def _member_external_id(member: DanglingMember) -> str:
    match member.kind:
        case DanglingMemberKind.ALBUM:
            return format_album_external_id(member.member_id)
        case DanglingMemberKind.COLLECTION:
            return format_collection_external_id(member.member_id)
        case DanglingMemberKind.IMAGE:
            return format_image_external_id(member.member_id)
        case DanglingMemberKind.VIDEO:
            return format_video_external_id(member.member_id)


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
                    f"{_path(m.collection_path, cwd)}: {m.kind} "
                    f"{_member_external_id(m)}",
                )
                for m in members
            ),
            "To investigate, run:",
            *(indent(_collection_check(c, cwd, gallery_dir)) for c in collections),
        ],
    )
