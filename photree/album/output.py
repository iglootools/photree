"""
Text for the kind of an album, failed JPEG conversions and album errors.

Formatters return plain, unindented text: callers indent it, and escape it
when they print with Rich markup on.
"""

from pathlib import Path

from photree.album.derived.browsable import CrossDeviceHardlinkError
from photree.album.derived.jpeg import JpegConversionFailure
from photree.album.fix.rm_upstream import (
    RmUpstreamRebuildNeededError,
    RmUpstreamRefusedError,
)
from photree.album.store.curated import AlbumKind
from photree.album.store.media_source import MediaSourceName
from photree.common.fs import relative_path
from photree.common.kebab import kebab
from photree.foundation.metadata_io import InvalidMetadataError
from photree.foundation.output import format_metadata_problem

LONE_SERIES = "its series groups no other album"

LONE_SERIES_FIX = (
    "Fine if others follow. Otherwise, put the words of the series in the title or "
    "the location, or write a route as 'Canmore → Banff'."
)


def format_kind(kind: AlbumKind | None) -> str:
    """Return the *kind* of an album, or what it counts as when nobody said."""
    return kebab(kind) if kind is not None else f"{kebab(AlbumKind.EVENT)} (default)"


def format_jpeg_failure(source: MediaSourceName, failure: JpegConversionFailure) -> str:
    """Return the ``source/file: reason`` line for a JPEG that failed to convert."""
    reason = str(failure.cause) if failure.cause is not None else "unknown error"
    return f"{source}/{failure.filename}: {reason}"


def format_os_error(exc: OSError, cwd: Path) -> str:
    """Return *exc*'s reason, naming the file it concerns relative to *cwd*."""
    match exc.strerror, exc.filename:
        case str() as reason, str() | Path() as filename:
            return f"{reason}: {relative_path(Path(filename), cwd)}"
        case str() as reason, _:
            return reason
        case _:
            return format_album_error(exc)


def format_album_error(exc: BaseException) -> str:
    """
    Return the one-line message for an error an album operation raised.

    Names the option that gets past it, where there is one; any other error
    is shown as raised.
    """
    match exc:
        case CrossDeviceHardlinkError(src=src, dst=dst):
            return (
                f"Cannot create hardlink across filesystems: {src} → {dst}. "
                "Use --link-mode symlink instead."
            )
        case RmUpstreamRefusedError(
            media_source=media_source,
            kind=kind,
            key_count=key_count,
        ):
            return (
                f"rm-upstream would delete all {key_count} {kind} of media source "
                f"{media_source!r}; refusing without --force"
            )
        case RmUpstreamRebuildNeededError(
            media_source=media_source,
            directories=directories,
        ):
            return (
                f"{', '.join(directories)} of media source {media_source!r} "
                "have to be rebuilt: a refresh failed or was interrupted; run "
                "'photree album refresh' before --rm-upstream"
            )
        case InvalidMetadataError(path=path):
            return f"Invalid metadata in {path}: {format_metadata_problem(exc)}"
        case _:
            return str(exc)
