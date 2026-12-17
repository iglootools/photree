"""Read and write the EXIF capture dates of an album's media files."""

from datetime import datetime, timedelta
from pathlib import Path

from photree.common import exif as common_exif
from photree.common.exif import (
    ExifDateChange,
    ExifTagReader,
    read_exif_timestamps_by_file as _generic_read_by_file,
)

# First match wins. CreationDate leads because an edited iOS video's CreateDate is
# when the edit was rendered (docs/internals.md, EXIF date matching).
TIMESTAMP_TAGS = ["CreationDate", "DateTimeOriginal", "CreateDate"]


def read_exif_timestamps_by_file(
    files: list[Path],
    *,
    exiftool: ExifTagReader | None = None,
) -> list[tuple[Path, datetime]]:
    """
    Return ``(file, capture timestamp)`` pairs for the *files* whose date is readable.

    Reads the tags in :data:`TIMESTAMP_TAGS` order and silently skips files with
    none of them. Runs a transient exiftool when *exiftool* is ``None``.
    """
    return _generic_read_by_file(files, TIMESTAMP_TAGS, exiftool=exiftool)


def plan_exif_date(files: list[Path], date: str) -> tuple[ExifDateChange, ...]:
    """Plan setting the date of an album's files, read in tag priority."""
    return common_exif.plan_exif_date(files, date, TIMESTAMP_TAGS)


def plan_exif_date_time(
    files: list[Path],
    timestamp: str,
) -> tuple[ExifDateChange, ...]:
    """Plan setting the full timestamp of an album's files, read in tag priority."""
    return common_exif.plan_exif_date_time(files, timestamp, TIMESTAMP_TAGS)


def plan_exif_shift(files: list[Path], delta: timedelta) -> tuple[ExifDateChange, ...]:
    """Plan shifting the timestamps of an album's files, read in tag priority."""
    return common_exif.plan_exif_shift(files, delta, TIMESTAMP_TAGS)
