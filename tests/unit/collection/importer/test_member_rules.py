from photree.album.store.media_source import MediaKey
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
from photree.collection.store.protocol import MemberId, MemberType
from photree.foundation.ids import AlbumId, CollectionId, MediaId

_TRIP = AlbumId("trip")
_SECRET = AlbumId("secret")
_TARGET = CollectionId("target")
_PARENT = CollectionId("parent")
_GRANDPARENT = CollectionId("grandparent")
_SIBLING = CollectionId("sibling")
_PHOTO = MediaId("photo-1")

_HIDDEN = CollectionId("hidden")

_PRIVATE_MEDIA = ScannedMedia(_PHOTO, MemberType.IMAGE, None, MediaKey("0001"))

_INDEX = GalleryIndex(
    albums=(
        ScannedAlbum(_TRIP, "2024-07-14 - Trip", "2024-07-14", ()),
        ScannedAlbum(
            _SECRET,
            "2024-07-15 - Secret [private]",
            "2024-07-15",
            (_PRIVATE_MEDIA,),
            private=True,
        ),
    ),
    collections=(
        ScannedCollection(_TARGET, "2024 - Target"),
        ScannedCollection(_HIDDEN, "2024 - Hidden [private]", private=True),
        ScannedCollection(_PARENT, "2024 - Parent", collections=(_TARGET,)),
        ScannedCollection(_GRANDPARENT, "Grandparent", collections=(_PARENT,)),
        ScannedCollection(_SIBLING, "2024 - Sibling"),
    ),
)


def _entry(member_type: MemberType, member_id: MemberId) -> ResolvedEntry:
    return ResolvedEntry(member_id, None, member_type, member_id)


def _kinds(
    *entries: ResolvedEntry,
    private: bool = False,
) -> list[tuple[str, MemberRuleErrorKind]]:
    return [
        (e.entry, e.kind)
        for e in check_member_rules(_TARGET, entries, _INDEX, private=private)
    ]


class TestPrivateMembers:
    def test_private_members_are_refused_in_a_non_private_collection(self) -> None:
        assert _kinds(
            _entry(MemberType.ALBUM, _SECRET),
            _entry(MemberType.IMAGE, _PHOTO),
            _entry(MemberType.COLLECTION, _HIDDEN),
            _entry(MemberType.ALBUM, _TRIP),
        ) == [
            (_SECRET, MemberRuleErrorKind.PRIVATE_MEMBER),
            (_PHOTO, MemberRuleErrorKind.PRIVATE_MEMBER),
            (_HIDDEN, MemberRuleErrorKind.PRIVATE_MEMBER),
        ]

    def test_private_collection_takes_private_members(self) -> None:
        assert (
            _kinds(
                _entry(MemberType.ALBUM, _SECRET),
                _entry(MemberType.IMAGE, _PHOTO),
                private=True,
            )
            == []
        )


class TestMembershipCycles:
    def test_collection_containing_the_target_is_refused(self) -> None:
        assert _kinds(
            _entry(MemberType.COLLECTION, _PARENT),
            _entry(MemberType.COLLECTION, _GRANDPARENT),
            _entry(MemberType.COLLECTION, _TARGET),
            _entry(MemberType.COLLECTION, _SIBLING),
        ) == [
            (_PARENT, MemberRuleErrorKind.MEMBERSHIP_CYCLE),
            (_GRANDPARENT, MemberRuleErrorKind.MEMBERSHIP_CYCLE),
            (_TARGET, MemberRuleErrorKind.MEMBERSHIP_CYCLE),
        ]

    def test_error_names_the_member(self) -> None:
        entry = ResolvedEntry("2024 - Parent", None, MemberType.COLLECTION, _PARENT)

        assert check_member_rules(_TARGET, (entry,), _INDEX, private=False) == (
            MemberRuleError(
                "2024 - Parent",
                MemberRuleErrorKind.MEMBERSHIP_CYCLE,
                MemberType.COLLECTION,
                _PARENT,
            ),
        )
