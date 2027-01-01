"""
Text for a batch refresh (``albums refresh``, ``gallery refresh``): its failures.

Also words the derived-data failures of a batch import, which ends with the
same refresh. Plain text.
"""

from photree.album.derived.faces.failures import FaceFailure
from photree.album.derived.faces.output import format_face_failures
from photree.album.derived.jpeg import JpegConversionFailure
from photree.album.output import format_jpeg_failure
from photree.album.store.media_source import MediaSourceName


def format_jpeg_failures(
    failures: tuple[tuple[MediaSourceName, JpegConversionFailure], ...],
) -> list[str]:
    """One unindented ``source/file: reason`` line per JPEG that failed to convert."""
    return [format_jpeg_failure(source, failure) for source, failure in failures]


def format_derived_failures(
    jpeg_failures: tuple[tuple[MediaSourceName, JpegConversionFailure], ...],
    face_failures: tuple[tuple[MediaSourceName, FaceFailure], ...],
) -> list[str]:
    """One phrase per kind of derived data that failed, naming every file."""
    jpeg = "; ".join(format_jpeg_failures(jpeg_failures))
    faces = "; ".join(format_face_failures(face_failures))
    return [
        *([f"jpeg conversion failed: {jpeg}"] if jpeg else []),
        *([f"face detection failed: {faces}"] if faces else []),
    ]
