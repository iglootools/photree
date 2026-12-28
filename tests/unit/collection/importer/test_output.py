from datetime import datetime

from photree.collection.importer.member_rules import (
    MemberRuleError,
    MemberRuleErrorKind,
)
from photree.collection.importer.output import (
    format_member_rule_error,
    format_resolution_error,
)
from photree.collection.importer.resolve import ResolutionError, ResolutionErrorKind
from photree.collection.store.protocol import MemberType
from photree.foundation.ids import AlbumId, CollectionId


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
    def test_private_member_names_its_type(self) -> None:
        error = MemberRuleError(
            "2024-07-15 - Secret [private]",
            MemberRuleErrorKind.PRIVATE_MEMBER,
            MemberType.ALBUM,
            AlbumId("secret"),
        )

        assert format_member_rule_error(error) == (
            "[2024-07-15 - Secret [private]] private album: a collection without "
            "the [private] tag cannot hold private members"
        )

    def test_cycle_names_the_entry(self) -> None:
        error = MemberRuleError(
            "2024 - Faves",
            MemberRuleErrorKind.MEMBERSHIP_CYCLE,
            MemberType.COLLECTION,
            CollectionId("faves"),
        )

        assert format_member_rule_error(error) == (
            "[2024 - Faves] membership cycle: this collection would contain "
            "itself through it"
        )
