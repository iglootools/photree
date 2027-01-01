"""
Output formatting for the per-file failures of a refresh of derived data.

The JPEG conversions and face detections that failed, and the images the image
engine does not support, shared by refresh, import, gallery import and check.

Formatters return unindented lines; nested detail lines are indented relative
to their heading with :func:`~photree.common.output.formatting.indent`, and the call
site decides how deep the whole block sits.

Formatters return Rich markup: every user-derived value (album and media
source names, paths, filenames, issue messages) is escaped with
:func:`~photree.common.output.formatting.markup_escape` here, so callers print the
result with markup enabled and must not escape it again.
"""

from collections.abc import Sequence

from photree.album.derived.faces.failures import FaceFailure
from photree.album.derived.faces.output import format_face_failures
from photree.album.derived.jpeg import JpegConversionFailure
from photree.album.derived.unsupported import UnsupportedImage
from photree.album.output import format_jpeg_failure
from photree.album.store.media_source import MediaSourceName
from photree.common.output.formatting import (
    CROSS,
    WARNING,
    indent,
    markup_escape,
)


def jpeg_failures_report(
    failures: tuple[tuple[MediaSourceName, JpegConversionFailure], ...],
) -> str:
    """Format the files that could not be converted to JPEG, as Rich markup."""
    return "\n".join(
        [
            f"{CROSS} jpeg: {len(failures)} file(s) could not be converted",
            *(
                indent(
                    markup_escape(format_jpeg_failure(source, failure)),
                    2,
                )
                for source, failure in failures
            ),
        ],
    )


def face_failures_report(
    failures: tuple[tuple[MediaSourceName, FaceFailure], ...],
) -> str:
    """Format the images face detection failed on, as Rich markup."""
    return "\n".join(
        [
            f"{CROSS} face detection failed for {len(failures)} image(s)",
            *(
                indent(markup_escape(line), 2)
                for line in format_face_failures(failures)
            ),
        ],
    )


def derived_failures_report(
    jpeg_failures: tuple[tuple[MediaSourceName, JpegConversionFailure], ...],
    face_failures: tuple[tuple[MediaSourceName, FaceFailure], ...],
    album_dir: str,
) -> str:
    """
    Report the per-file failures of a refresh of derived data.

    Shared by every command that refreshes derived data (refresh, import,
    gallery import), so a partial refresh reads — and is retried — the same
    way everywhere. Rich markup, with user text escaped.
    """
    flag = markup_escape(f'--album-dir "{album_dir}"')
    return "\n".join(
        [
            *(
                [
                    jpeg_failures_report(jpeg_failures),
                    (
                        f"Run 'photree album refresh --refresh-jpeg {flag}'"
                        " to retry the conversions."
                    ),
                ]
                if jpeg_failures
                else []
            ),
            *(
                [
                    face_failures_report(face_failures),
                    (
                        f"Run 'photree album detect-faces {flag}'"
                        " to retry face detection."
                    ),
                ]
                if face_failures
                else []
            ),
        ],
    )


def unsupported_images_report(
    images: Sequence[UnsupportedImage],
    *,
    icon: str = WARNING,
) -> str:
    """
    Format the images an image engine cannot read, as Rich markup.

    One line per image, under what it was to be made into. The user is told that
    the images are fine, and what would convert them.
    """
    engines = ", ".join(dict.fromkeys(image.engine for image in images))
    return "\n".join(
        [
            (
                f"{icon} {len(images)} image(s) not supported by the image engine"
                f" ({markup_escape(engines)})"
            ),
            *(
                indent(markup_escape(f"{image.directory}: {image.file_name}"), 2)
                for image in images
            ),
            indent(
                "The images themselves are kept, and so is the JPEG of each that had "
                "one.\nRefresh the album on a Mac, or with a later release of photree, "
                "to convert them.",
            ),
        ],
    )
