"""What ``photree gallery curated import`` prints, as plain text."""

from pathlib import Path

from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.gallery.curated import (
    CuratedChangeKind,
    CuratedImportErrorKind,
    CuratedImportPlan,
    CuratedImportRefusal,
)

_PROBLEMS = {
    CuratedImportErrorKind.NO_ID: (
        "No album ID (.photree/album.yaml) beside the curated files:",
        "Copy each album's album.yaml from the gallery, or export again.",
    ),
    CuratedImportErrorKind.DUPLICATE_ID: (
        "Several directories have the same album ID:",
        "Keep one directory per album.",
    ),
    CuratedImportErrorKind.UNKNOWN_ALBUM: (
        "No album of the gallery has the ID of:",
        "Remove these directories to import the others.",
    ),
    CuratedImportErrorKind.DIFFERENT: (
        "The gallery has another version of:",
        "Run again with --overwrite to replace them.",
    ),
}


def format_curated_refusal(refusal: CuratedImportRefusal, cwd: Path) -> str:
    """Return every reason an import was refused, grouped, each with its fix."""
    return "\n\n".join(
        [
            *(
                "\n".join([title, *(indent(p) for p in paths), fix])
                for kind, (title, fix) in _PROBLEMS.items()
                if (
                    paths := [
                        str(relative_path(problem.path, cwd))
                        for problem in refusal.problems
                        if problem.kind is kind
                    ]
                )
            ),
            "Nothing was imported.",
        ],
    )


def format_curated_import(plan: CuratedImportPlan, cwd: Path, *, dry_run: bool) -> str:
    """Return the files an import wrote, or would write, and their count."""
    added = sum(c.kind is CuratedChangeKind.ADD for c in plan.changes)
    replaced = len(plan.changes) - added
    would = "would be " if dry_run else ""
    return "\n".join(
        [
            *(f"{c.kind}: {relative_path(c.path, cwd)}" for c in plan.changes),
            format_dry_run(
                f"{added} curated file(s) {would}added, {replaced} {would}replaced, "
                f"{plan.unchanged} unchanged.",
                dry_run=dry_run,
            ),
        ],
    )
