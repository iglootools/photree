from pathlib import Path

import pytest

from photree.album.id import format_album_external_id, generate_album_id
from photree.collection.check import CollectionCheckIssue, CollectionIssueCode
from photree.collection.id import generate_collection_id
from photree.collection.output import (
    format_collection_issue,
    format_issue_suggestions,
    format_member_origin,
)
from photree.collection.store.protocol import (
    CollectionKind,
    CollectionMetadata,
    MemberType,
)
from photree.foundation.ids import AlbumId, CollectionId, MediaId
from photree.foundation.naming import NamingIssue, NamingIssueCode


class TestFormatCollectionIssue:
    def test_missing_member_shows_external_id(self) -> None:
        album_id = generate_album_id()
        issue = CollectionCheckIssue(
            CollectionIssueCode.MISSING_ALBUM,
            member_type=MemberType.ALBUM,
            member_id=album_id,
        )

        assert format_collection_issue(issue) == (
            f"album {format_album_external_id(album_id)} not found in gallery"
        )

    def test_invalid_member_id_is_shown_as_written(self) -> None:
        issue = CollectionCheckIssue(
            CollectionIssueCode.INVALID_MEMBER_ID,
            member_type=MemberType.IMAGE,
            member_id=MediaId("not-a-uuid"),
        )

        assert format_collection_issue(issue) == "image not-a-uuid is not a valid ID"

    def test_invalid_collection_id_is_shown_as_written(self) -> None:
        issue = CollectionCheckIssue(
            CollectionIssueCode.INVALID_ID,
            invalid_id=CollectionId("not-a-uuid"),
        )

        assert format_collection_issue(issue) == "id: not-a-uuid is not a valid ID"

    @pytest.mark.parametrize(
        ("name_date", "said"),
        [("2024", "is dated 2024"), (None, "has no date")],
    )
    def test_event_date_differing_names_both_dates(
        self,
        name_date: str | None,
        said: str,
    ) -> None:
        issue = CollectionCheckIssue(
            CollectionIssueCode.EVENT_DATE_DIFFERS,
            name_date=name_date,
            expected_date="2023-05",
        )

        assert format_collection_issue(issue) == (
            f"the event {said}, but what it holds is from 2023-05"
        )

    def test_member_of_another_event_names_the_event(self) -> None:
        issue = CollectionCheckIssue(
            CollectionIssueCode.IN_ANOTHER_EVENT,
            member_type=MemberType.ALBUM,
            member_id=AlbumId("x"),
            other_event="2024-07 - Iceland",
        )

        assert format_collection_issue(issue) == (
            "album x is also in the event '2024-07 - Iceland'"
        )

    def test_member_not_allowed_says_what_the_kind_holds(self) -> None:
        issue = CollectionCheckIssue(
            CollectionIssueCode.MEMBER_NOT_ALLOWED,
            member_type=MemberType.ALBUM,
            member_id=AlbumId("x"),
            collection_kind=CollectionKind.THEME,
        )

        assert format_collection_issue(issue) == (
            "album x cannot be in it: a theme holds only what its filter matches"
        )

    def test_membership_cycle_names_the_member(self) -> None:
        issue = CollectionCheckIssue(
            CollectionIssueCode.MEMBERSHIP_CYCLE,
            member_type=MemberType.COLLECTION,
            member_id=CollectionId("x"),
        )

        assert format_collection_issue(issue) == (
            "collection x contains this event back (membership cycle)"
        )

    def test_naming_issue_is_rendered_after_name(self) -> None:
        issue = CollectionCheckIssue(
            CollectionIssueCode.NAMING,
            naming_issue=NamingIssue(NamingIssueCode.INVALID_TAG, "secret"),
        )

        assert format_collection_issue(issue) == (
            'name: tag "secret" is not allowed (allowed: private)'
        )


class TestFormatIssueSuggestions:
    def test_missing_metadata_suggests_init(self) -> None:
        cwd = Path("/gallery")

        assert format_issue_suggestions(
            [CollectionCheckIssue(CollectionIssueCode.NO_METADATA)],
            cwd / "collections" / "Best Of",
            cwd,
        ) == [
            (
                "Run 'photree collection init --collection-dir "
                '"collections/Best Of"\' to initialize the collection.'
            ),
        ]

    def test_same_fix_is_suggested_once(self) -> None:
        issues = [
            CollectionCheckIssue(
                CollectionIssueCode.IN_ANOTHER_EVENT,
                member_type=MemberType.ALBUM,
                member_id=member_id,
                other_event="2024-07 - Iceland",
            )
            for member_id in map(AlbumId, "xy")
        ]

        assert len(format_issue_suggestions(issues, Path("c"), Path())) == 1

    def test_missing_member_suggests_nothing(self) -> None:
        issue = CollectionCheckIssue(
            CollectionIssueCode.MISSING_ALBUM,
            member_type=MemberType.ALBUM,
            member_id=AlbumId("x"),
        )

        assert format_issue_suggestions([issue], Path("c"), Path()) == []


@pytest.mark.parametrize(
    ("kind", "follows_album", "origin"),
    [
        (CollectionKind.EVENT, None, "curated"),
        (CollectionKind.EVENT, True, "follows its album"),
        (CollectionKind.SELECTION, None, "curated"),
        (CollectionKind.ERA, None, "query"),
        (CollectionKind.THEME, None, "query"),
        (None, None, ""),
    ],
)
def test_member_origin(
    kind: CollectionKind | None,
    *,
    follows_album: bool | None,
    origin: str,
) -> None:
    metadata = CollectionMetadata(
        id=generate_collection_id(),
        follows_album=follows_album,
    )

    assert format_member_origin(kind, metadata) == origin
