"""
Face pipeline failure records — pure data, no ML dependencies.

Kept apart from :mod:`.refresh` so the check/import/refresh output layers can
report failures without importing the face-detection stack at CLI startup.
"""

from dataclasses import dataclass
from enum import StrEnum


class FaceFailureStage(StrEnum):
    """The step of the face pipeline at which an image failed."""

    THUMBNAIL = "thumbnail"
    DETECTION = "detection"


class FaceFailureKind(StrEnum):
    """How an image failed at its stage."""

    ERROR = "error"
    """The step raised :attr:`FaceFailure.cause`."""
    NO_THUMBNAIL = "no-thumbnail"
    """Thumbnail generation returned no thumbnail."""
    NO_PREVIOUS_STATE = "no-previous-state"
    """A thumbnail to reuse, but no processing state to take its size from."""


@dataclass(frozen=True)
class FaceFailure:
    """One image that could not be thumbnailed or analysed, and how."""

    key: str
    stage: FaceFailureStage
    kind: FaceFailureKind
    cause: Exception | None = None
