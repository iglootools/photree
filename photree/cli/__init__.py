"""The ``photree`` console entry point and its root command group."""

import sys
from collections.abc import Callable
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
from photree.cli.app import app
from photree.clihelpers.config_errors import format_config_error
from photree.clihelpers.console import err_console
from photree.clihelpers.resolution import format_invalid_metadata
from photree.clihelpers.runtime import Runtime
from photree.common.fs import FileDeletionError
from photree.common.output.fs import format_file_deletion_error
from photree.common.output.sysdeps import format_missing_troubleshoot
from photree.common.sysdeps import MissingSystemDependencyError
from photree.config import ConfigError
from photree.foundation.metadata_io import InvalidMetadataError

__all__ = ["app", "main"]


type _DomainError = (
    InvalidMetadataError
    | MediaSourceConflictError
    | PartialImportError
    | ModelChecksumError
    | ModelDownloadError
    | FileDeletionError
)

_DOMAIN_ERRORS = (
    InvalidMetadataError,
    MediaSourceConflictError,
    PartialImportError,
    ModelChecksumError,
    ModelDownloadError,
    FileDeletionError,
)


def _format_domain_error(exc: _DomainError, cwd: Path) -> str:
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


def main(*, run: Callable[..., object] = app, runtime: Runtime | None = None) -> None:
    """
    Run the console entry point.

    Runs *run* (the app) with *runtime* (the real one by default) as every
    command's ``ctx.obj``, turning the domain errors no command handled into a
    message and an exit code instead of a traceback.
    """
    resolved = runtime if runtime is not None else Runtime()
    try:
        run(obj=resolved)
    except MissingSystemDependencyError as exc:
        # Safety net for code paths not fronted by require_system_deps: without
        # it a missing binary surfaces as an unhandled traceback.
        err_console.print(str(exc), markup=False)
        err_console.print("")
        err_console.print(format_missing_troubleshoot(exc.missing))
        sys.exit(1)
    except _DOMAIN_ERRORS as exc:
        err_console.print(_format_domain_error(exc, resolved.cwd()), markup=False)
        sys.exit(1)
    except ConfigError as exc:
        # Safety net for config reads not handled by the command: an invalid
        # config file is a configuration error (exit 2), not a traceback.
        err_console.print(format_config_error(exc), markup=False)
        sys.exit(2)
