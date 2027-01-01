"""The external form of every ID, ``prefix_base58``: writing and reading it."""

import uuid as _uuid
from enum import StrEnum, auto

from photree.common.base58 import base58_decode, base58_encode
from photree.common.kebab import kebab
from photree.foundation.ids import ExternalId


def format_external_id(type_prefix: str, internal_id: str) -> ExternalId:
    """Convert an internal UUID string to ``prefix_base58`` external form."""
    return ExternalId(
        f"{type_prefix}_{base58_encode(_uuid.UUID(internal_id).bytes)}",
    )


def is_valid_id(internal_id: str) -> bool:
    """Return whether *internal_id* is a UUID, which a hand-edited file may not hold."""
    try:
        _uuid.UUID(internal_id)
    except ValueError:
        return False
    else:
        return True


def format_id_or_raw(type_prefix: str, internal_id: str) -> str:
    """Return the external ID, or one that is not a valid UUID as it is written."""
    return (
        format_external_id(type_prefix, internal_id)
        if is_valid_id(internal_id)
        else internal_id
    )


class InvalidExternalIdKind(StrEnum):
    """Why an external ID failed to parse."""

    WRONG_PREFIX = auto()
    """No ``prefix_`` part, or a prefix other than the expected one."""
    MALFORMED = auto()
    """The base58 part is not valid base58 or does not decode to a UUID."""


class InvalidExternalIdError(ValueError):
    """An external ID that does not parse as ``<expected_prefix>_<base58>``."""

    def __init__(
        self,
        value: str,
        expected_prefix: str,
        kind: InvalidExternalIdKind,
    ) -> None:
        """Build the error from the ID given, the prefix expected and the kind."""
        super().__init__(
            f"Invalid external ID '{value}' ({kebab(kind)}),"
            f" expected '{expected_prefix}_...'",
        )
        self.value = value
        self.expected_prefix = expected_prefix
        self.kind = kind


def parse_external_id(external_id: str, expected_prefix: str) -> str:
    """
    Parse an external album ID.

    Raises :class:`InvalidExternalIdError` on a wrong prefix or an encoded
    part that is not a base58-encoded UUID.
    """
    prefix, sep, encoded = external_id.partition("_")
    if not sep or prefix != expected_prefix:
        raise InvalidExternalIdError(
            external_id,
            expected_prefix,
            InvalidExternalIdKind.WRONG_PREFIX,
        )
    else:
        try:
            return str(_uuid.UUID(bytes=base58_decode(encoded)))
        except ValueError as exc:
            # base58_decode rejects characters outside the alphabet;
            # UUID(bytes=...) rejects anything that is not exactly 16 bytes.
            raise InvalidExternalIdError(
                external_id,
                expected_prefix,
                InvalidExternalIdKind.MALFORMED,
            ) from exc
