from datetime import datetime

import pytest

from photree.collection.importer.member_rules import (
    MemberRuleError,
    MemberRuleErrorKind,
)
from photree.collection.importer.output import (
    format_member_rule_error,
    format_resolution_error,
)
from photree.collection.importer.resolve import ResolutionError, ResolutionErrorKind
from photree.collection.store.protocol import CollectionKind, MemberType
from photree.foundation.ids import AlbumId, CollectionId, MediaId


class TestFormatResolutionError:
    def test_entry_without_date_hint_shows_the_entry_alone(self) -> None:
        error = ResolutionError("IMG_0001.HEIC", ResolutionErrorKind.NOT_FOUND)

        assert format_resolution_error(error) == (
            "[IMG_0001.HEIC] not found in gallery"
        )

    def test_date_hint_tells_apart_entries_with_the_same_value(self) -> None:
        error = ResolutionError(
            "IMG_0001.HEIC",
            ResolutionErrorKind.NOT_FOUND,
            date_hint=datetime(2024, 8, 10),
        )

        assert format_resolution_error(error) == (
            "[IMG_0001.HEIC] (date 2024-08-10T00:00:00) not found in gallery"
        )


class TestFormatMemberRuleError:
    @pytest.mark.parametrize(
        ("error", "message"),
        [
            (
                MemberRuleError(
                    "IMG_0001.HEIC",
                    MemberRuleErrorKind.PRIVATE_MEDIA,
                    MemberType.IMAGE,
                    MediaId("photo"),
                ),
                (
                    "[IMG_0001.HEIC] image from a private album: a selection without "
                    "the [private] tag cannot hold it"
                ),
            ),
            (
                MemberRuleError(
                    "2024 - Faves",
                    MemberRuleErrorKind.MEMBERSHIP_CYCLE,
                    MemberType.COLLECTION,
                    CollectionId("faves"),
                ),
                (
                    "[2024 - Faves] membership cycle: this event would contain itself "
                    "through it"
                ),
            ),
            (
                MemberRuleError(
                    "2024-07-14 - Trip",
                    MemberRuleErrorKind.IN_ANOTHER_EVENT,
                    MemberType.ALBUM,
                    AlbumId("trip"),
                    other_event="2024-07 - Iceland",
                ),
                (
                    "[2024-07-14 - Trip] already in the event '2024-07 - Iceland': an "
                    "album or an event is in one event at most"
                ),
            ),
            (
                MemberRuleError(
                    "IMG_0001.HEIC",
                    MemberRuleErrorKind.NOT_ALLOWED,
                    MemberType.IMAGE,
                    MediaId("photo"),
                    collection_kind=CollectionKind.EVENT,
                ),
                (
                    "[IMG_0001.HEIC] image cannot be in it: an event holds only albums "
                    "and other events"
                ),
            ),
        ],
        ids=lambda value: value.kind if isinstance(value, MemberRuleError) else "",
    )
    def test_names_the_entry_and_the_rule(
        self,
        error: MemberRuleError,
        message: str,
    ) -> None:
        assert format_member_rule_error(error) == message
