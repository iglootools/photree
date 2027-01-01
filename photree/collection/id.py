"""Collection IDs: generation and conversion to and from the external form."""

from uuid import uuid7

from photree.foundation.external_id import format_external_id, parse_external_id
from photree.foundation.ids import CollectionId, ExternalId

COLLECTION_ID_PREFIX = "collection"


def generate_collection_id() -> CollectionId:
    """Generate a new UUID v7 string for a collection."""
    return CollectionId(str(uuid7()))


def format_collection_external_id(internal_id: CollectionId) -> ExternalId:
    """Convert an internal UUID string to ``collection_base58`` external form."""
    return format_external_id(COLLECTION_ID_PREFIX, internal_id)


def parse_collection_external_id(external_id: str) -> CollectionId:
    """Convert ``collection_base58`` external form back to a UUID string."""
    return CollectionId(parse_external_id(external_id, COLLECTION_ID_PREFIX))
