"""Text for the face pipeline's failures (plain text, unindented)."""

from photree.album.derived.faces.failures import FaceFailure, FaceFailureKind
from photree.album.store.media_source import MediaSourceName


def format_face_failure_reason(failure: FaceFailure) -> str:
    """Return why one image failed at its stage."""
    match failure.kind:
        case FaceFailureKind.ERROR:
            return str(failure.cause)
        case FaceFailureKind.NO_THUMBNAIL:
            return "thumbnail generation produced no result"
        case FaceFailureKind.NO_PREVIOUS_STATE:
            return "no previous state to reuse thumbnail from"


def format_face_failures(
    failures: tuple[tuple[MediaSourceName, FaceFailure], ...],
) -> list[str]:
    """One unindented ``source/key (stage): reason`` line per failed image."""
    return [
        f"{ms_name}/{failure.key} ({failure.stage}): "
        f"{format_face_failure_reason(failure)}"
        for ms_name, failure in failures
    ]
