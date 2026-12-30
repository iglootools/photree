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
from photree.collection.store.protocol import CollectionKind, MemberId, MemberType
from photree.foundation.ids import AlbumId, CollectionId, MediaId

_TRIP = AlbumId("trip")
_TAKEN = AlbumId("taken")
_MINE = AlbumId("mine")
_SECRET = AlbumId("secret")
_TARGET = CollectionId("target")
_PARENT = CollectionId("parent")
_GRANDPARENT = CollectionId("grandparent")
_SIBLING = CollectionId("sibling")
_BEST = CollectionId("best")
_PHOTO = MediaId("photo-1")


_PRIVATE_MEDIA = ScannedMedia(_PHOTO, MemberType.IMAGE, None, MediaKey("0001"))

_INDEX = GalleryIndex(
    albums=(
        ScannedAlbum(_TRIP, "2024-07-14 - Trip", "2024-07-14", ()),
        ScannedAlbum(_TAKEN, "2024-07-16 - Taken", "2024-07-16", ()),
        ScannedAlbum(
            _SECRET,
            "2024-07-15 - Secret [private]",
            "2024-07-15",
            (_PRIVATE_MEDIA,),
            private=True,
        ),
    ),
    collections=(
        ScannedCollection(_TARGET, "2024 - Target", CollectionKind.EVENT, (_MINE,)),
        ScannedCollection(
            _PARENT,
            "2024 - Parent",
            CollectionKind.EVENT,
            albums=(_TAKEN,),
            collections=(_TARGET,),
        ),
        ScannedCollection(
            _GRANDPARENT,
            "Grandparent",
            CollectionKind.EVENT,
            collections=(_PARENT,),
        ),
        ScannedCollection(_SIBLING, "2024 - Sibling", CollectionKind.EVENT),
        ScannedCollection(_BEST, "Best", CollectionKind.SELECTION),
    ),
)


def _entry(member_type: MemberType, member_id: MemberId) -> ResolvedEntry:
    return ResolvedEntry(member_id, None, member_type, member_id)


def _kinds(
    collection_id: CollectionId,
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
                _TARGET,
                CollectionKind.EVENT,
                _entry(MemberType.ALBUM, _TRIP),
                _entry(MemberType.ALBUM, _MINE),
                _entry(MemberType.ALBUM, _SECRET),
                _entry(MemberType.COLLECTION, _SIBLING),
            )
            == []
        )

    def test_media_and_selections_are_refused(self) -> None:
        assert _kinds(
            _TARGET,
            CollectionKind.EVENT,
            _entry(MemberType.IMAGE, _PHOTO),
            _entry(MemberType.COLLECTION, _BEST),
        ) == [
            (_PHOTO, MemberRuleErrorKind.NOT_ALLOWED),
            (_BEST, MemberRuleErrorKind.NOT_ALLOWED),
        ]

    def test_album_of_another_event_is_refused_naming_it(self) -> None:
        entry = _entry(MemberType.ALBUM, _TAKEN)

        assert check_member_rules(
            _TARGET,
            CollectionKind.EVENT,
            (entry,),
            _INDEX,
            private=False,
        ) == (
            MemberRuleError(
                _TAKEN,
                MemberRuleErrorKind.IN_ANOTHER_EVENT,
                MemberType.ALBUM,
                _TAKEN,
                collection_kind=CollectionKind.EVENT,
                other_event="2024 - Parent",
            ),
        )

    def test_event_containing_the_target_is_refused(self) -> None:
        assert _kinds(
            _TARGET,
            CollectionKind.EVENT,
            _entry(MemberType.COLLECTION, _GRANDPARENT),
        ) == [(_GRANDPARENT, MemberRuleErrorKind.MEMBERSHIP_CYCLE)]


class TestSelections:
    def test_takes_albums_and_events_wherever_they_are(self) -> None:
        assert (
            _kinds(
                _BEST,
                CollectionKind.SELECTION,
                _entry(MemberType.ALBUM, _TAKEN),
                _entry(MemberType.ALBUM, _SECRET),
                _entry(MemberType.COLLECTION, _TARGET),
            )
            == []
        )

    def test_takes_no_selection(self) -> None:
        assert _kinds(
            CollectionId("other"),
            CollectionKind.SELECTION,
            _entry(MemberType.COLLECTION, _BEST),
        ) == [(_BEST, MemberRuleErrorKind.NOT_ALLOWED)]

    def test_media_of_a_private_album_needs_a_private_selection(self) -> None:
        photo = _entry(MemberType.IMAGE, _PHOTO)

        assert _kinds(_BEST, CollectionKind.SELECTION, photo) == [
            (_PHOTO, MemberRuleErrorKind.PRIVATE_MEDIA),
        ]
        assert _kinds(_BEST, CollectionKind.SELECTION, photo, private=True) == []
