"""The album domain errors every command may raise, and their wording."""

from pathlib import Path

from photree.album.cli.face_model_error import (
    format_model_checksum_error,
    format_model_download_error,
)
from photree.album.cli.media_source_conflict import format_media_source_conflict
from photree.album.derived.faces.model import ModelChecksumError, ModelDownloadError
from photree.album.store.media_sources_discovery import MediaSourceConflictError
from photree.clihelpers.resolution import format_invalid_metadata
from photree.common.filechanges import FileDeletionError
from photree.common.output.fs import format_file_deletion_error
from photree.foundation.metadata_io import InvalidMetadataError

type DomainError = (
    InvalidMetadataError
    | MediaSourceConflictError
    | ModelChecksumError
    | ModelDownloadError
    | FileDeletionError
)

DOMAIN_ERRORS = (
    InvalidMetadataError,
    MediaSourceConflictError,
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
        case ModelChecksumError():
            # Raised where the face model first loads, deep in a refresh or an
            # import: whichever command got there, the run cannot detect faces.
            return format_model_checksum_error(exc)
        case ModelDownloadError():
            return format_model_download_error(exc)
        case FileDeletionError():
            # A command that deletes (fix, rm-media) stopped partway, and what
            # it had deleted is back.
            return format_file_deletion_error(exc, cwd)
