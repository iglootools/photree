"""The album domain errors every command may raise, and their wording."""

from pathlib import Path

from photree.album.cli.face_model_error import (
    format_model_checksum_error,
    format_model_download_error,
)
from photree.album.cli.media_source_conflict import format_media_source_conflict
from photree.album.faces.model import ModelChecksumError, ModelDownloadError
from photree.album.output import format_partial_import
from photree.album.store.media_sources_discovery import MediaSourceConflictError
from photree.album.store.partial_import import PartialImportError
from photree.clihelpers.resolution import format_invalid_metadata
from photree.common.fs import FileDeletionError
from photree.common.output.fs import format_file_deletion_error
from photree.foundation.metadata_io import InvalidMetadataError

type DomainError = (
    InvalidMetadataError
    | MediaSourceConflictError
    | PartialImportError
    | ModelChecksumError
    | ModelDownloadError
    | FileDeletionError
)

DOMAIN_ERRORS = (
    InvalidMetadataError,
    MediaSourceConflictError,
    PartialImportError,
    ModelChecksumError,
    ModelDownloadError,
    FileDeletionError,
)


def format_domain_error(exc: DomainError, cwd: Path) -> str:
    """Word an error of the album domain that no command handled closer."""
    match exc:
        case InvalidMetadataError():
            # A corrupt metadata file must stop the run legibly, never be
            # treated as absent (which would mint new IDs).
            return format_invalid_metadata(exc, cwd)
        case MediaSourceConflictError():
            # An iOS/std name clash is a user-fixable album problem.
            return format_media_source_conflict(exc, cwd)
        case PartialImportError():
            # Raised by whatever would delete, move, rewrite or copy the media
            # of an album whose import did not finish, before it touches it.
            return format_partial_import(exc, cwd)
        case ModelChecksumError():
            # Raised where the face model first loads, deep in a refresh or an
            # import: whichever command got there, the run cannot detect faces.
            return format_model_checksum_error(exc)
        case ModelDownloadError():
            return format_model_download_error(exc)
        case FileDeletionError():
            # A destructive command (fix, rm-media) stopped partway: say which
            # files are already gone, since the run cannot be retried as if
            # nothing happened.
            return format_file_deletion_error(exc, cwd)
