"""
Text for an album step of a batch that failed: its reason and its progress labels.

Plain text: the progress bar and the failure report escape it.
"""

from photree.album.batch.cmd_handler.detect_faces import IncompleteFaceDetectionError
from photree.album.batch.cmd_handler.refresh import IncompleteRefreshError
from photree.album.batch.output.refresh import (
    format_derived_failures,
    format_jpeg_failures,
)
from photree.album.derived.faces.output import format_face_failures
from photree.album.output import format_album_error


def format_step_error_labels(exc: Exception) -> tuple[str, ...]:
    """
    Return the short labels the progress line shows for a failed album step.

    An album refreshed or analysed only in part gets one label per file that
    failed; any other error is shown as raised.
    """
    match exc:
        case IncompleteRefreshError(result=result):
            return (
                *format_jpeg_failures(result.jpeg_failures),
                *format_face_failures(result.face_failures),
            )
        case IncompleteFaceDetectionError(failures=failures):
            return tuple(format_face_failures(failures))
        case _:
            return (format_album_error(exc),)


def format_step_error(exc: Exception) -> str:
    """Return the one-line reason a failed album step is reported with."""
    match exc:
        case IncompleteRefreshError(result=result):
            return "; ".join(
                format_derived_failures(result.jpeg_failures, result.face_failures),
            )
        case _:
            return "; ".join(format_step_error_labels(exc))
