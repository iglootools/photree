"""
Names of the import staging entries an album carries.

Import staging entries are named ``to-import-{ios,std}-<media-source>``. Each
targets a specific media source: iOS sources use the directory (and an
optional sibling ``.csv``) as a selection list matched against Image Capture;
std sources place their files directly under ``orig/`` and ``edit/``.

``to-import-gps-tracks`` is another kind: it holds the recordings of the outing the
album shows, which the refresh of the gallery files among its GPS tracks.

Shared by the importer (which consumes the entries) and the album check
(which must not flag them as unexpected directories), so it lives at the
album level rather than inside either.
"""

import re

from photree.album.store.media_source import MediaSourceName, MediaSourceType

TO_IMPORT_PREFIX = "to-import-"

GPS_IMPORT_DIR = f"{TO_IMPORT_PREFIX}gps-tracks"

STAGING_DIR_RE = re.compile(rf"^{re.escape(TO_IMPORT_PREFIX)}(ios|std)-(.+)$")
"""``to-import-<kind>-<name>``; group 1 is the kind, group 2 the source name."""

STAGING_CSV_RE = re.compile(rf"^{re.escape(TO_IMPORT_PREFIX)}ios-(.+)\.csv$")
"""``to-import-ios-<name>.csv``; group 1 is the source name."""


def ios_import_dir(name: MediaSourceName) -> str:
    """Return the iOS import staging dir name (e.g. ``to-import-ios-main``)."""
    return f"{TO_IMPORT_PREFIX}{MediaSourceType.IOS}-{name}"


def ios_import_csv(name: MediaSourceName) -> str:
    """Return the iOS import CSV name (e.g. ``to-import-ios-main.csv``)."""
    return f"{ios_import_dir(name)}.csv"


def std_import_dir(name: MediaSourceName) -> str:
    """Return the std import staging dir name (e.g. ``to-import-std-nelu``)."""
    return f"{TO_IMPORT_PREFIX}{MediaSourceType.STD}-{name}"


def is_import_staging_dir(name: str) -> bool:
    """Return whether *name* is an import staging entry's name, of any kind."""
    return name == GPS_IMPORT_DIR or name.startswith(
        (f"{TO_IMPORT_PREFIX}ios-", f"{TO_IMPORT_PREFIX}std-"),
    )
