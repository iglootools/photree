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
from photree.collection.store.protocol import CollectionKind, MemberType

_SECRET_PHOTO = ScannedMedia("photo-1", MemberType.IMAGE, None, "0001")

_INDEX = GalleryIndex(
    albums=(
        ScannedAlbum("trip", "2024-07-14 - Trip", "2024-07-14", ()),
        ScannedAlbum("taken", "2024-07-16 - Taken", "2024-07-16", ()),
        ScannedAlbum(
            "secret",
            "2024-07-15 - Secret [private]",
            "2024-07-15",
            (_SECRET_PHOTO,),
            private=True,
        ),
    ),
    collections=(
        ScannedCollection("target", "2024 - Target", CollectionKind.EVENT, ("mine",)),
        ScannedCollection(
            "parent",
            "2024 - Parent",
            CollectionKind.EVENT,
            albums=("taken",),
            collections=("target",),
        ),
        ScannedCollection(
            "grandparent",
            "Grandparent",
            CollectionKind.EVENT,
            collections=("parent",),
        ),
        ScannedCollection("sibling", "2024 - Sibling", CollectionKind.EVENT),
        ScannedCollection("best", "Best", CollectionKind.SELECTION),
    ),
)


def _entry(member_type: MemberType, member_id: str) -> ResolvedEntry:
    return ResolvedEntry(member_id, None, member_type, member_id)


def _kinds(
    collection_id: str,
    kind: CollectionKind,
    *entries: ResolvedEntry,
    private: bool = False,
) -> list[tuple[str, MemberRuleErrorKind]]:
    return [
        (e.entry, e.kind)
        for e in check_member_rules(
            collection_id,
            kind,
            entries,
            _INDEX,
            private=private,
        )
    ]


class TestEvents:
    def test_albums_and_events_in_no_other_event_are_accepted(self) -> None:
        assert (
            _kinds(
                "target",
                CollectionKind.EVENT,
                _entry(MemberType.ALBUM, "trip"),
                _entry(MemberType.ALBUM, "mine"),
                _entry(MemberType.ALBUM, "secret"),
                _entry(MemberType.COLLECTION, "sibling"),
            )
            == []
        )

    def test_media_and_selections_are_refused(self) -> None:
        assert _kinds(
            "target",
            CollectionKind.EVENT,
            _entry(MemberType.IMAGE, "photo-1"),
            _entry(MemberType.COLLECTION, "best"),
        ) == [
            ("photo-1", MemberRuleErrorKind.NOT_ALLOWED),
            ("best", MemberRuleErrorKind.NOT_ALLOWED),
        ]

    def test_album_of_another_event_is_refused_naming_it(self) -> None:
        entry = _entry(MemberType.ALBUM, "taken")

        assert check_member_rules(
            "target",
            CollectionKind.EVENT,
            (entry,),
            _INDEX,
            private=False,
        ) == (
            MemberRuleError(
                "taken",
                MemberRuleErrorKind.IN_ANOTHER_EVENT,
                MemberType.ALBUM,
                "taken",
                collection_kind=CollectionKind.EVENT,
                other_event="2024 - Parent",
            ),
        )

    def test_event_containing_the_target_is_refused(self) -> None:
        assert _kinds(
            "target",
            CollectionKind.EVENT,
            _entry(MemberType.COLLECTION, "grandparent"),
        ) == [("grandparent", MemberRuleErrorKind.MEMBERSHIP_CYCLE)]


class TestSelections:
    def test_albums_and_events_are_refused(self) -> None:
        assert _kinds(
            "best",
            CollectionKind.SELECTION,
            _entry(MemberType.ALBUM, "trip"),
            _entry(MemberType.COLLECTION, "sibling"),
        ) == [
            ("trip", MemberRuleErrorKind.NOT_ALLOWED),
            ("sibling", MemberRuleErrorKind.NOT_ALLOWED),
        ]

    def test_media_of_a_private_album_needs_a_private_selection(self) -> None:
        photo = _entry(MemberType.IMAGE, "photo-1")

        assert _kinds("best", CollectionKind.SELECTION, photo) == [
            ("photo-1", MemberRuleErrorKind.PRIVATE_MEDIA),
        ]
        assert _kinds("best", CollectionKind.SELECTION, photo, private=True) == []
