"""
User-facing messages for gallery import.

Pure formatting helpers that return rich-markup strings, with user text
(paths, album names, issue messages) escaped via ``markup_escape``; the CLI
layer is responsible for printing them (see ``cli/ops.py``). The import
failure helpers at the bottom return plain text instead.
"""

from collections.abc import Sequence
from itertools import groupby
from operator import attrgetter
from pathlib import Path

from photree.album.derived.faces.output import format_face_failures
from photree.album.id import format_album_external_id
from photree.album.output import (
    LONE_SERIES,
    LONE_SERIES_FIX,
    format_album_error,
    format_jpeg_failure,
)
from photree.collection.events.joining import EventToJoin, NestedElsewhere
from photree.collection.id import format_collection_external_id
from photree.collection.store.protocol import MemberType
from photree.common.fs import relative_path
from photree.common.output.formatting import CROSS, WARNING, indent, markup_escape
from photree.foundation.ids import AlbumId, CollectionId, ExternalId
from photree.foundation.naming import NamingIssue, NamingIssueCode
from photree.foundation.output import format_naming_issue
from photree.gallery.cmd_handler.importer import AlbumImportFailure, BatchImportResult
from photree.gallery.importing.gps_intake import GpsIntake
from photree.gallery.importing.importer import TargetExistsError
from photree.gallery.importing.plan import (
    AlbumInEvent,
    AlbumPlan,
    ClobberConflict,
    GalleryDuplicate,
    GalleryImportPlan,
    SourceDuplicate,
)
from photree.gallery.importing.reimport_loss import ImportedDifference, ReimportLoss
from photree.gallery.suggestions.themes import ThemeSuggestion
from photree.gps_track.batch.output import format_gps_import


def _shown(path: Path, cwd: Path) -> str:
    """*path* relative to *cwd*, escaped for Rich markup."""
    return markup_escape(relative_path(path, cwd))


def _naming_block(album: Path, issues: tuple[NamingIssue, ...], cwd: Path) -> list[str]:
    return [
        f"{CROSS} {_shown(album, cwd)} — naming: {len(issues)} issue(s)",
        *(indent(markup_escape(format_naming_issue(issue)), 2) for issue in issues),
        *(
            [
                indent(
                    "Add --normalize-names to import it under its normalized name.",
                    2,
                ),
            ]
            if any(i.code is NamingIssueCode.NOT_NORMALIZED for i in issues)
            else []
        ),
    ]


def _structure_block(album: Path, cwd: Path) -> list[str]:
    return [
        (
            f"{CROSS} {_shown(album, cwd)} — no media source found "
            "(expected an ios-* or std-* archive directory)"
        ),
    ]


def _collision_block(date_str: str, names: tuple[str, ...]) -> list[str]:
    return [
        f"{CROSS} date collision on {date_str} (add part numbers to disambiguate):",
        *(indent(markup_escape(name), 2) for name in names),
    ]


def _duplicate_id_block(dup: SourceDuplicate, cwd: Path) -> list[str]:
    return [
        (
            f"{CROSS} duplicate album ID {format_album_external_id(dup.album_id)} "
            "among source albums:"
        ),
        *(indent(_shown(p, cwd), 2) for p in dup.paths),
    ]


def _gallery_duplicate_block(dup: GalleryDuplicate, cwd: Path) -> list[str]:
    album_dirs = " ".join(f'--album-dir "{_shown(p, cwd)}"' for p in dup.paths[1:])
    return [
        (
            f"{CROSS} {_shown(dup.source, cwd)} — its album ID "
            f"{format_album_external_id(dup.album_id)} is shared by several "
            "gallery albums:"
        ),
        *(indent(_shown(p, cwd), 2) for p in dup.paths),
        indent(
            f"Run 'photree albums fix --new-id {album_dirs}' to give new IDs to "
            "all but the first, or name the ones the source is not, then import "
            "again.",
            2,
        ),
    ]


def _clobber_block(conflict: ClobberConflict, cwd: Path) -> list[str]:
    match conflict.existing_id:
        case None:
            occupant = "a directory that is not an album (no album.yaml)"
            existing_id = "none"
            fix = (
                "Move that directory away, or rename the source album, "
                "before importing."
            )
        case str() as album_id:
            occupant = "a different album"
            existing_id = format_album_external_id(album_id)
            fix = "Rename the source album before importing."
    return [
        (
            f"{CROSS} {_shown(conflict.source, cwd)} — {occupant} "
            f"already occupies {_shown(conflict.existing, cwd)}"
        ),
        *(
            indent(line, 2)
            for line in (
                f"source id:   {format_album_external_id(conflict.source_id)}",
                f"existing id: {existing_id}",
                fix,
            )
        ),
    ]


def _file_lines(*groups: tuple[str, tuple[Path, ...]]) -> list[str]:
    """List each non-empty group of files under its label and count."""
    return [
        indent(line, 2)
        for label, files in groups
        if files
        for line in (
            f"{label}: {len(files)} file(s)",
            *(indent(markup_escape(f)) for f in files),
        )
    ]


def _loss_lines(loss: ReimportLoss) -> list[str]:
    return _file_lines(
        ("deleted (not in the source)", loss.deleted),
        ("replaced (different in the source)", loss.replaced),
    )


def _imported_difference_block(difference: ImportedDifference, cwd: Path) -> list[str]:
    source = _shown(difference.source, cwd)
    return [
        (
            f"{CROSS} {source} — already imported, but it differs from "
            f"{_shown(difference.existing, cwd)}:"
        ),
        *_file_lines(
            ("only in the source", difference.only_in_source),
            ("only in the gallery", difference.only_in_gallery),
            ("different content", difference.changed),
        ),
        indent(
            f"Run 'photree gallery import --reimport --album-dir \"{source}\"' to "
            "replace the gallery album with the source. To import only the albums "
            "that are not in the gallery yet, run 'photree gallery import-all' "
            "with --skip-imported.",
            2,
        ),
    ]


def _refused_loss_block(loss: ReimportLoss, cwd: Path) -> list[str]:
    return [
        (
            f"{CROSS} {_shown(loss.existing, cwd)} — reimporting "
            f"{_shown(loss.source, cwd)} would lose files of the gallery album:"
        ),
        *_loss_lines(loss),
        indent(
            "Copy what you want to keep into the source album, or add --force to "
            "lose these files.",
            2,
        ),
    ]


def format_forced_losses(losses: Sequence[ReimportLoss], cwd: Path) -> str:
    """Warn about the files of the gallery that forced reimports lose."""
    return "\n".join(
        line
        for loss in losses
        for line in (
            (
                f"{WARNING} {_shown(loss.existing, cwd)} — reimporting "
                f"{_shown(loss.source, cwd)} loses files of the gallery album:"
            ),
            *_loss_lines(loss),
        )
    )


def format_lone_series(names: Sequence[str]) -> str:
    """Warn about the new albums alone in their series."""
    return "\n".join(
        [
            *(f"{WARNING} {markup_escape(name)}: {LONE_SERIES}" for name in names),
            indent(LONE_SERIES_FIX, 2),
        ],
    )


def format_import_errors(plan: GalleryImportPlan, cwd: Path) -> str:
    """Format every pre-import validation error as a single block."""
    blocks = [
        *(_naming_block(album, issues, cwd) for album, issues in plan.naming_errors),
        *(_structure_block(album, cwd) for album in plan.structure_errors),
        *(_collision_block(d, names) for d, names in plan.date_collisions),
        *(_duplicate_id_block(dup, cwd) for dup in plan.source_duplicate_ids),
        *(_clobber_block(conflict, cwd) for conflict in plan.clobber_conflicts),
        *(_gallery_duplicate_block(dup, cwd) for dup in plan.gallery_duplicate_ids),
        *(_refused_loss_block(loss, cwd) for loss in plan.refused_losses),
        *(_imported_difference_block(d, cwd) for d in plan.imported_differences),
        [_event_conflict_block(c, cwd) for c in plan.event_conflicts],
    ]
    return "\n".join(line for block in blocks for line in block)


def format_normalized_imports(plans: Sequence[AlbumPlan], cwd: Path) -> str:
    """List the albums imported under another name than their source's."""
    return "\n".join(
        [
            "Names normalized:",
            *(
                indent(f"{_shown(p.source, cwd)}\n→ {markup_escape(p.target.name)}")
                for p in plans
            ),
        ],
    )


def _event_chain(event: EventToJoin) -> str:
    """Return the name of *event*, after those of the events around it."""
    name = markup_escape(event.path.name) + (" (new)" if event.is_new else "")
    return name if event.within is None else f"{_event_chain(event.within)} / {name}"


def format_joined_events(plans: Sequence[AlbumPlan]) -> str:
    """List the events the albums of *plans* go into, each with its albums."""
    events = dict.fromkeys(p.event for p in plans if p.event is not None)
    return "\n".join(
        [
            "Events of the new albums:",
            *(
                indent(
                    "\n".join(
                        [
                            _event_chain(event),
                            *(
                                indent(markup_escape(p.target.name))
                                for p in plans
                                if p.event == event
                            ),
                        ],
                    ),
                )
                for event in events
            ),
        ],
    )


def _event_conflict_block(conflict: AlbumInEvent | NestedElsewhere, cwd: Path) -> str:
    match conflict:
        case AlbumInEvent(source, event):
            return (
                f"{CROSS} {_shown(source, cwd)} — already in the event "
                f"{_shown(event, cwd)}: import it without --event"
            )
        case NestedElsewhere(event, holder):
            return (
                f"{CROSS} {_shown(event, cwd)} — already nested in "
                f"{_shown(holder, cwd)}, so it cannot be where --event puts it"
            )


THEME_SUGGESTIONS_HINT = (
    "To add those that belong to a theme, give them the activity or the location it "
    "looks for. To stop suggesting the others, run 'photree collection "
    "decline-suggestions -c <theme> <id>...'."
)


def format_member_id(suggestion: ThemeSuggestion) -> ExternalId:
    """Return the external ID of the album or event suggested."""
    return (
        format_album_external_id(AlbumId(suggestion.member_id))
        if suggestion.member_type is MemberType.ALBUM
        else format_collection_external_id(CollectionId(suggestion.member_id))
    )


def format_theme_suggestions(
    suggestions: tuple[ThemeSuggestion, ...],
    gallery_dir: Path,
) -> list[str]:
    """Return a line for each theme, then one for each of its suggestions."""
    # The ID too: an album and the event that holds it often have one name.
    return [
        line
        for (theme_id, theme), group in groupby(
            suggestions,
            key=attrgetter("theme_id", "theme"),
        )
        for line in (
            (
                f"{format_collection_external_id(theme_id)}  "
                f"{relative_path(theme, gallery_dir)}"
            ),
            *(indent(f"{format_member_id(s)}  {s.member.name}") for s in group),
        )
    ]


def format_skipped(plans: list[AlbumPlan], cwd: Path, *, compared: bool) -> str:
    """Format the skipped albums, and whether they were *compared* with the source."""
    content = "with the same content" if compared else "content not compared"
    return "\n".join(
        [
            f"Skipped (already imported, {content}):",
            *(
                f"{WARNING} {_shown(plan.existing or plan.target, cwd)}"
                for plan in plans
            ),
        ],
    )


def format_import_error(exc: ValueError | OSError, cwd: Path) -> str:
    """
    Describe an import that raised, with paths relative to *cwd*.

    Plain text (print with ``markup=False``): it also feeds progress-bar
    labels, which escape it themselves.
    """
    match exc:
        case TargetExistsError():
            return (
                f"Target already exists: {relative_path(exc.target, cwd)} — an "
                "album with the same name is already in the gallery."
            )
        case OSError(filename=str() | Path() as filename):
            # A rename names its destination too: with albums/ on a volume of
            # its own, the move out of the staging area fails with EXDEV, and
            # the two paths say which filesystems differ.
            paths = " -> ".join(
                str(relative_path(Path(path), cwd))
                for path in (filename, exc.filename2)
                if path is not None
            )
            return f"{exc.strerror or type(exc).__name__}: {paths}"
        case _:
            return format_album_error(exc)


def format_import_failure_labels(
    failure: AlbumImportFailure,
    cwd: Path,
) -> tuple[str, ...]:
    """One label per reason an album of a batch did not import cleanly (plain text)."""
    return (
        *((format_import_error(failure.error, cwd),) if failure.error else ()),
        *(format_jpeg_failure(source, jpeg) for source, jpeg in failure.jpeg_failures),
        *format_face_failures(failure.face_failures),
    )


def format_import_all_summary(
    result: BatchImportResult,
    check_failed: list[Path],
    skipped: int,
    *,
    dry_run: bool = False,
) -> str:
    """Format the ``gallery import-all`` tally: imports, failures, checks, skips."""
    imported = len(result.imported)
    parts = [
        (
            f"{imported} album(s) would be imported"
            if dry_run
            else f"{imported} album(s) imported"
        ),
        f"{len(result.failures)} failed",
        *([f"{len(check_failed)} failed post-import check"] if check_failed else []),
        *([f"{skipped} skipped"] if skipped else []),
    ]
    return f"{', '.join(parts)}." if dry_run else f"Done. {', '.join(parts)}."


def import_all_failed(result: BatchImportResult, check_failed: list[Path]) -> bool:
    """Tell whether ``gallery import-all`` exits 1: an import or a check failed."""
    return bool(result.failures or check_failed)


def format_gps_intake(intake: GpsIntake, cwd: Path) -> str:
    """Return the GPS track of each recording, and what the albums and events get."""
    return "\n".join(
        [
            *(format_gps_import(done, cwd) for done in intake.imports),
            *(
                f"{relative_path(album, cwd)}: linked to {', '.join(links)}"
                for album, links in intake.links.items()
            ),
            *(
                f"{relative_path(event, cwd)}: now {', '.join(activities)}"
                for event, activities in intake.event_activities.items()
            ),
        ],
    )
