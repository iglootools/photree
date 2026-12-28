"""
Read when, how far and doing what a recording was made, from its file.

The formats are FIT, GPX, TCX, and Google Earth's KML and KMZ.
"""

import zipfile
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from photree.gps_track.parsing.fit import FIT_ERRORS, read_fit
from photree.gps_track.parsing.protocol import (
    RecordingError,
    RecordingErrorKind,
    RecordingFacts,
)
from photree.gps_track.parsing.xml import XML_ERRORS, read_xml

_READERS: dict[str, Callable[[IO[bytes]], RecordingFacts | None]] = {
    ".fit": read_fit,
    ".gpx": read_xml,
    ".tcx": read_xml,
    ".kml": read_xml,
    ".kmz": read_xml,
}


RECORDING_EXTENSIONS = frozenset(_READERS)
"""The extensions of the formats photree reads, in lower case."""


@contextmanager
def _open(path: Path) -> Generator[IO[bytes]]:
    """Open *path*, or the document a KMZ file is the archive of."""
    if path.suffix.lower() != ".kmz":
        with path.open("rb") as file:
            yield file
        return
    with zipfile.ZipFile(path) as archive:
        document = next(n for n in archive.namelist() if n.lower().endswith(".kml"))
        with archive.open(document) as file:
            yield file


def read_recording(path: Path) -> RecordingFacts:
    """
    Return what the recording at *path* says.

    Raises :class:`~photree.gps_track.parsing.protocol.RecordingError` when photree
    cannot read it, or when none of its points says when it was reached.
    """
    reader = _READERS.get(path.suffix.lower())
    if reader is None:
        raise RecordingError(path, RecordingErrorKind.UNKNOWN_FORMAT)
    try:
        with _open(path) as file:
            facts = reader(file)
    except (*FIT_ERRORS, *XML_ERRORS, zipfile.BadZipFile, StopIteration) as exc:
        raise RecordingError(path, RecordingErrorKind.MALFORMED) from exc
    if facts is None:
        raise RecordingError(path, RecordingErrorKind.NO_TIME)
    return facts
