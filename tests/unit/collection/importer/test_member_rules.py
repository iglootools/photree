from photree.collection.importer.member_rules import (
    MemberRuleError,
    MemberRuleErrorKind,
    check_member_rules,
)
from photree.collection.importer.resolve import (
    GalleryIndex,
    ResolvedEntry,
    ScannedAlbum,
    ScannedCollection,
    ScannedMedia,
)
from photree.collection.store.protocol import MemberType
from photree.foundation.ids import AlbumId

_SECRET_PHOTO = ScannedMedia("photo-1", MemberType.IMAGE, None, "0001")

_INDEX = GalleryIndex(
    albums=(
        ScannedAlbum(AlbumId("trip"), "2024-07-14 - Trip", "2024-07-14", ()),
        ScannedAlbum(
            AlbumId("secret"),
            "2024-07-15 - Secret [private]",
            "2024-07-15",
            (_SECRET_PHOTO,),
            private=True,
        ),
    ),
    collections=(
        ScannedCollection("target", "2024 - Target"),
        ScannedCollection("hidden", "2024 - Hidden [private]", private=True),
        ScannedCollection("parent", "2024 - Parent", collections=("target",)),
        ScannedCollection("grandparent", "Grandparent", collections=("parent",)),
        ScannedCollection("sibling", "2024 - Sibling"),
    ),
)


def _entry(member_type: MemberType, member_id: str) -> ResolvedEntry:
    return ResolvedEntry(member_id, None, member_type, member_id)


def _kinds(
    *entries: ResolvedEntry,
    private: bool = False,
) -> list[tuple[str, MemberRuleErrorKind]]:
    return [
        (e.entry, e.kind)
        for e in check_member_rules("target", entries, _INDEX, private=private)
    ]


class TestPrivateMembers:
    def test_private_members_are_refused_in_a_non_private_collection(self) -> None:
        assert _kinds(
            _entry(MemberType.ALBUM, "secret"),
            _entry(MemberType.IMAGE, "photo-1"),
            _entry(MemberType.COLLECTION, "hidden"),
            _entry(MemberType.ALBUM, "trip"),
        ) == [
            ("secret", MemberRuleErrorKind.PRIVATE_MEMBER),
            ("photo-1", MemberRuleErrorKind.PRIVATE_MEMBER),
            ("hidden", MemberRuleErrorKind.PRIVATE_MEMBER),
        ]

    def test_private_collection_takes_private_members(self) -> None:
        assert (
            _kinds(
                _entry(MemberType.ALBUM, "secret"),
                _entry(MemberType.IMAGE, "photo-1"),
                private=True,
            )
            == []
        )


class TestMembershipCycles:
    def test_collection_containing_the_target_is_refused(self) -> None:
        assert _kinds(
            _entry(MemberType.COLLECTION, "parent"),
            _entry(MemberType.COLLECTION, "grandparent"),
            _entry(MemberType.COLLECTION, "target"),
            _entry(MemberType.COLLECTION, "sibling"),
        ) == [
            ("parent", MemberRuleErrorKind.MEMBERSHIP_CYCLE),
            ("grandparent", MemberRuleErrorKind.MEMBERSHIP_CYCLE),
            ("target", MemberRuleErrorKind.MEMBERSHIP_CYCLE),
        ]

    def test_error_names_the_member(self) -> None:
        entry = ResolvedEntry("2024 - Parent", None, MemberType.COLLECTION, "parent")

        assert check_member_rules("target", (entry,), _INDEX, private=False) == (
            MemberRuleError(
                "2024 - Parent",
                MemberRuleErrorKind.MEMBERSHIP_CYCLE,
                MemberType.COLLECTION,
                "parent",
            ),
        )
