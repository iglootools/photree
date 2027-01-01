"""
The types of the IDs photree gives what it manages.

An internal ID is a UUID, in the form the metadata files hold it: one type per
kind of thing, so that an album's cannot be passed for a collection's. An
external ID is what a user reads and types. The conversions between the two are
in each package's ``id`` module.
"""

from typing import NewType

AlbumId = NewType("AlbumId", str)
"""The internal ID of an album."""

CollectionId = NewType("CollectionId", str)
"""The internal ID of a collection."""

MediaId = NewType("MediaId", str)
"""
The internal ID of an image or a video.

One type for both: an album draws the IDs of its images and its videos from one
pool, and everything but the external form handles the two alike.
"""

GpsTrackId = NewType("GpsTrackId", str)
"""The internal ID of a GPS track."""

GpsRecordingId = NewType("GpsRecordingId", str)
"""The internal ID of a recording of a GPS track."""

RegionId = NewType("RegionId", str)
"""The ID of a region: the word the user gave it in the gallery's regions."""

PersonId = NewType("PersonId", str)
"""
The ID of a person, as ``person_<base58>``.

Unlike the others, it is held in its external form: both files that have it are
the user's own, who copies it from one to the other.
"""

FaceClusterId = NewType("FaceClusterId", str)
"""The internal ID of a cluster of faces, kept when the faces are clustered again."""

CommandId = NewType("CommandId", str)
"""The ID of one run of a command that changes files, in the command log."""

ExternalId = NewType("ExternalId", str)
"""An ID as ``<prefix>_<base58>``, whose prefix says what it is the ID of."""
