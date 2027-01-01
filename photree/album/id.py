"""Album and media IDs: generation, and their external form."""

import uuid as _uuid

from photree.foundation.external_id import format_external_id, parse_external_id
from photree.foundation.ids import AlbumId, ExternalId, MediaId

ALBUM_ID_PREFIX = "album"
IMAGE_ID_PREFIX = "image"
VIDEO_ID_PREFIX = "video"


def generate_album_id() -> AlbumId:
    """Return a new album ID: a UUIDv7 string."""
    return AlbumId(str(_uuid.uuid7()))


def generate_media_id() -> MediaId:
    """Return a new image or video ID: a UUIDv7 string."""
    return MediaId(str(_uuid.uuid7()))


def parse_album_external_id(external_id: str) -> AlbumId:
    """
    Return the ID of the album whose external form is *external_id*.

    Raises :class:`InvalidExternalIdError` when *external_id* is not one.
    """
    return AlbumId(parse_external_id(external_id, ALBUM_ID_PREFIX))


def format_album_external_id(internal_id: AlbumId) -> ExternalId:
    """Return the ``album_<base58>`` external form of an album's UUID."""
    return format_external_id(ALBUM_ID_PREFIX, internal_id)


def format_image_external_id(internal_id: MediaId) -> ExternalId:
    """Return the ``image_<base58>`` external form of an image's UUID."""
    return format_external_id(IMAGE_ID_PREFIX, internal_id)


def format_video_external_id(internal_id: MediaId) -> ExternalId:
    """Return the ``video_<base58>`` external form of a video's UUID."""
    return format_external_id(VIDEO_ID_PREFIX, internal_id)
