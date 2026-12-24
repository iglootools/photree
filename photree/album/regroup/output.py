"""Rendering of album splits and merges: plain text, printed without markup."""

from collections.abc import Sequence
from pathlib import Path

from photree.album.output import format_naming_issue
from photree.album.regroup.merge import AlbumMergePlan
from photree.album.regroup.rules import RegroupError, RegroupErrorKind
from photree.album.regroup.split import AlbumSplitPlan, SplitPart
from photree.common.fs import relative_path
from photree.common.output.formatting import indent

_MAX_LISTED = 10


def _format_list(names: Sequence[str]) -> str:
    hidden = len(names) - _MAX_LISTED
    return "\n".join(
        [
            *(indent(name) for name in names[:_MAX_LISTED]),
            *([indent(f"... and {hidden} more")] if hidden > 0 else []),
        ],
    )


def format_regroup_error(exc: RegroupError, cwd: Path) -> str:
    """Word a refusal to split or merge, with how to get past it."""
    return f"{_format_problem(exc, cwd)}\nNothing was changed."


def _format_problem(exc: RegroupError, cwd: Path) -> str:
    path = relative_path(exc.path, cwd)
    listed = _format_list(exc.names)
    match exc.kind:
        case RegroupErrorKind.NOT_AN_ALBUM:
            return (
                f"{path} is not an album: it has no album ID, or no media source.\n"
                f"Run 'photree album init --album-dir \"{path}\"' to give it an ID."
            )
        case RegroupErrorKind.INVALID_NAME:
            issues = "\n".join(indent(format_naming_issue(i)) for i in exc.issues)
            return f'Invalid album name "{exc.path.name}":\n{issues}'
        case RegroupErrorKind.TARGET_EXISTS:
            return f"{path} already exists. Rename it first."
        case RegroupErrorKind.NO_SUCH_MEDIA_SOURCE:
            asked, *available = exc.names
            return (
                f'{path} has no "{asked}" media source to count. It has: '
                f"{', '.join(available)}.\n"
                "Name one with --media-source, or count them all with "
                "--all-media-sources."
            )
        case RegroupErrorKind.NO_CAPTURE_DATES:
            return (
                f"No photo or video to count in {path} has a capture date to split "
                "by. Run 'photree album fix-exif' to set them."
            )
        case RegroupErrorKind.TOO_MANY_PARTS:
            return f"{path} would need a part number above 99. Raise --max-media."
        case RegroupErrorKind.DATE_COLLISION:
            return (
                "The new albums would share a date, or a part number, with:\n"
                f"{listed}\n"
                "Merge them with this one first ('photree albums merge'), or give "
                "them other part numbers."
            )
        case RegroupErrorKind.DUPLICATE_ALBUM:
            return f"{path} is listed more than once."
        case RegroupErrorKind.DIFFERENT_GALLERIES:
            return (
                f"{path} is not in the same gallery as {', '.join(exc.names)}. "
                "Import it there first ('photree gallery import')."
            )
        case RegroupErrorKind.MIXED_PRIVACY:
            return (
                f"Only one of {path} and {', '.join(exc.names)} is [private]: "
                "private and public photos do not share an album."
            )
        case RegroupErrorKind.MEDIA_SOURCE_TYPE_MISMATCH:
            return (
                "These media sources are iOS in one album and std in another:\n"
                f"{listed}\nRename them in one of the albums first."
            )
        case RegroupErrorKind.MEDIA_CONFLICT:
            return (
                "These files are in an album listed before theirs too, under the "
                f"same name or number:\n{listed}\n"
                "Remove the duplicates with 'photree album rm-media' first, or "
                "keep the albums apart if they are other photos."
            )
        case RegroupErrorKind.EXTRA_FILES:
            return (
                "These files belong to no media source, and the merge would delete "
                f"them with their album:\n{listed}\n"
                "Move them elsewhere, or import them, first."
            )


def _format_media(media: Sequence[tuple[str, int]]) -> str:
    return ", ".join(f"{name}: {count}" for name, count in media)


def _format_part(part: SplitPart, cwd: Path) -> str:
    return f"{relative_path(part.album_dir, cwd)} ({_format_media(part.media)})"


def format_split(plan: AlbumSplitPlan, cwd: Path, *, dry_run: bool) -> str:
    """Return what the split did, or would do: a line per album, with its media."""
    verb = "Would split" if dry_run else "Split"
    album = relative_path(plan.album_dir, cwd)
    return "\n".join(
        [
            f"{verb} {album} into {len(plan.parts)} albums:",
            *(indent(_format_part(part, cwd)) for part in plan.parts),
        ],
    )


def format_nothing_to_split(plan: AlbumSplitPlan, max_media: int, cwd: Path) -> str:
    """Say why the split leaves the album whole."""
    album = relative_path(plan.album_dir, cwd)
    return (
        f"Nothing to split: {album} holds {plan.counted} media (maximum {max_media})."
        if plan.counted <= max_media
        else f"Not split: the {plan.counted} media of {album} were all taken on one "
        "day, and an album of several days is only split between days. Rename it to "
        "that day to split it into parts."
    )


def format_split_warnings(
    plan: AlbumSplitPlan,
    max_media: int,
    cwd: Path,
    *,
    extra_flags: str = "",
) -> tuple[str, ...]:
    """
    Return a warning for each thing about the split the user should look at.

    *extra_flags* are the options of this run a suggested command repeats, each
    after a space.
    """
    placed = (
        ("No capture date, placed beside the photo before it", plan.undated),
        (
            "Taken outside the album's dates, placed at their nearest end",
            plan.out_of_range,
        ),
    )
    return (
        *(f"{problem}: {_format_media(media)}" for problem, media in placed if media),
        *(
            f"{part.counted} media in one day, over the maximum of {max_media}. Run "
            "'photree album split --album-dir "
            f'"{relative_path(part.album_dir, cwd)}"{extra_flags}\' to split that '
            "day into parts."
            for part in plan.parts
            if part.counted > max_media
        ),
    )


def format_merge(plan: AlbumMergePlan, cwd: Path, *, dry_run: bool) -> str:
    """Return what the merge did, or would do."""
    verb = "Would merge" if dry_run else "Merged"
    target = relative_path(plan.target, cwd)
    return "\n".join(
        [
            f"{verb} {len(plan.merged) + 1} albums into {target}:",
            indent(str(relative_path(plan.album_dir, cwd))),
            *(
                indent(
                    f"{relative_path(album.album_dir, cwd)} "
                    f"({sum(len(files) for _, files in album.files)} files)",
                )
                for album in plan.merged
            ),
        ],
    )


def format_refresh_suggestions(album_dirs: Sequence[Path], cwd: Path) -> str:
    """Return the refresh to run on each of *album_dirs*, which no gallery manages."""
    return "\n".join(
        [
            "",
            "Not in a gallery, so not refreshed. When done, run:",
            *(
                indent(f'photree album refresh --album-dir "{relative_path(d, cwd)}"')
                for d in album_dirs
            ),
        ],
    )


def format_updated_collections(
    collections: Sequence[Path],
    cwd: Path,
    *,
    dry_run: bool,
) -> str:
    """List the collections updated to follow the albums."""
    verb = "Would update" if dry_run else "Updated"
    return "\n".join(
        [
            f"{verb} the collections listing them:",
            *(indent(str(relative_path(c, cwd))) for c in collections),
        ],
    )
