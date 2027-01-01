import errno
from pathlib import Path

from photree.album.id import format_album_external_id, format_image_external_id
from photree.collection.id import format_collection_external_id
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
    CollectionRefreshResult,
)
from photree.collection.store.protocol import MemberType
from photree.foundation.ids import AlbumId, CollectionId, MediaId
from photree.foundation.naming import NamingIssue, NamingIssueCode
from photree.gallery.browsable.refresh import (
    BrowsableRefreshError,
    BrowsableRefreshErrorKind,
    DanglingMember,
)
from photree.gallery.cli.refresh_output import (
    format_browsable_error,
    format_collection_changes,
    format_collection_refresh_error,
    format_dangling_members,
)

CWD = Path("/gallery")
ALBUM = CWD / "albums" / "2024" / "2024-07-14 - Trip"
COLLECTION = CWD / "collections" / "events" / "2024" / "2024-07 - Summer"
SOME_ID = "00000000-0000-0000-0000-000000000001"
ALBUM_ID = AlbumId(SOME_ID)
COLLECTION_ID = CollectionId(SOME_ID)
MEDIA_ID = MediaId(SOME_ID)
ALBUM_CHECK = "'photree album check --album-dir \"albums/2024/2024-07-14 - Trip\"'"
COLLECTION_CHECK = (
    "'photree collection check --dir \"collections/events/2024/2024-07 - Summer\"'"
)


class TestFormatCollectionChanges:
    def test_no_change_says_so(self) -> None:
        assert format_collection_changes(CollectionRefreshResult()) == ["no changes"]

    def test_every_change_is_listed(self) -> None:
        result = CollectionRefreshResult(
            renamed=(("A", "B"), ("C", "D")),
            updated=("E",),
            created=("People", "Celebrations"),
        )

        assert format_collection_changes(result) == [
            "renamed: A -> B",
            "renamed: C -> D",
            "updated: E",
            "new theme categories: People, Celebrations",
        ]


class TestFormatCollectionRefreshError:
    def test_album_naming_lists_each_issue(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.ALBUM_NAMING,
            path=ALBUM,
            naming_issues=(NamingIssue(NamingIssueCode.INVALID_DATE, "2024-02-30"),),
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "album albums/2024/2024-07-14 - Trip: name breaks the naming "
            "convention\n"
            '  date "2024-02-30" is not a valid calendar date or its range ends '
            "before it starts\n"
            f"Rename the album; run {ALBUM_CHECK} for details."
        )

    def test_collection_naming_lists_each_issue(self) -> None:
        collection = CWD / "collections" / "events" / "2024" / "2024-13 - Foo"
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.COLLECTION_NAMING,
            path=collection,
            naming_issues=(NamingIssue(NamingIssueCode.INVALID_DATE, "2024-13"),),
        )

        message = format_collection_refresh_error(error, CWD, CWD)

        assert message.splitlines()[:2] == [
            (
                "collection collections/events/2024/2024-13 - Foo: name breaks "
                "the naming convention"
            ),
            (
                '  date "2024-13" is not a valid calendar date or its range ends '
                "before it starts"
            ),
        ]
        assert message.splitlines()[2].startswith(
            "Rename the collection; run 'photree collection check",
        )

    def test_album_missing_metadata(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.ALBUM_MISSING_METADATA,
            path=ALBUM,
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "album albums/2024/2024-07-14 - Trip: album metadata cannot be read\n"
            f"Run {ALBUM_CHECK} to investigate."
        )

    def test_album_unreadable_kind(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.ALBUM_UNREADABLE_CURATED,
            path=ALBUM,
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "album albums/2024/2024-07-14 - Trip: its .photree/curated/metadata.yaml "
            "cannot be read, or has an unknown kind\n"
            "Correct it by hand, then run 'photree gallery refresh'."
        )

    def test_unknown_region(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.UNKNOWN_REGION,
            path=CWD / "collections" / "themes" / "Places and trips" / "Alps",
            name="alsp",
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "theme collections/themes/Places and trips/Alps: looks for the region "
            "'alsp', which the gallery does not have\n"
            "Run 'photree gallery list-regions' to see those it has. Correct the "
            "theme, or add the region, then run 'photree gallery refresh'."
        )

    def test_unknown_era(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.UNKNOWN_ERA,
            path=CWD / "collections" / "themes" / "Places and trips" / "Lisbon",
            name="0190-era",
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "theme collections/themes/Places and trips/Lisbon: looks at the era of "
            "the ID '0190-era', which the gallery does not have\n"
            "Put the era back, or correct .photree/collection.yaml in the theme by "
            "hand, then run 'photree gallery refresh'."
        )

    def test_unknown_group(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.UNKNOWN_GROUP,
            path=CWD / "collections" / "themes" / "People" / "Friends",
            name="Padlers",
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "theme collections/themes/People/Friends: looks for the group of people "
            "'Padlers', which the gallery does not have\n"
            "Run 'photree gallery people group list' to see those it has. Correct "
            "the theme, or the name of the group, then run 'photree gallery refresh'."
        )

    def test_event_that_cannot_be_created(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS,
            target=COLLECTION,
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "cannot create the event collections/events/2024/2024-07 - Summer: "
            "something is there\n"
            "Move it elsewhere, then run 'photree gallery refresh'."
        )

    def test_event_that_cannot_be_removed(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.EVENT_NOT_REMOVED,
            path=COLLECTION,
            cause=PermissionError(13, "Permission denied"),
        )

        assert format_collection_refresh_error(error, CWD, CWD).startswith(
            "cannot remove collections/events/2024/2024-07 - Summer: ",
        )

    def test_collection_unreadable_metadata(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.COLLECTION_UNREADABLE_METADATA,
            path=COLLECTION,
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "collection collections/events/2024/2024-07 - Summer: collection metadata "
            f"cannot be read\nRun {COLLECTION_CHECK} to investigate."
        )

    def test_date_collision_names_the_albums(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.DATE_COLLISION,
            name="2024-07-14",
            album_names=("2024-07-14 - A", "2024-07-14 - B"),
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "date collision on 2024-07-14: 2024-07-14 - A, 2024-07-14 - B\n"
            "Add part numbers to disambiguate; run 'photree gallery check' for "
            "the full report."
        )

    def test_name_taken_names_both(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS,
            path=COLLECTION,
            target=COLLECTION.with_name("2024-07 - Taken"),
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "cannot rename collections/events/2024/2024-07 - Summer: "
            "collections/events/2024/2024-07 - Taken is already taken\n"
            "Rename one of the two, then run 'photree gallery refresh'."
        )

    def test_in_several_events_lists_them(self) -> None:
        other = COLLECTION.with_name("2024-07 - Other")
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.IN_SEVERAL_EVENTS,
            path=ALBUM,
            events=(COLLECTION, other),
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "albums/2024/2024-07-14 - Trip is in several events:\n"
            "  collections/events/2024/2024-07 - Summer\n"
            "  collections/events/2024/2024-07 - Other\n"
            "An album or an event is in one event at most: remove it from the "
            ".photree/collection.yaml of the others, then run "
            "'photree gallery refresh'."
        )

    def test_collection_without_kind_says_where_it_goes(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.COLLECTION_WITHOUT_KIND,
            path=CWD / "collections" / "2024" / "2024 - Trip",
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "collections/2024/2024 - Trip is in no directory of a collection "
            "kind.\nMove it into collections/events/, collections/eras/, "
            "collections/themes/ or collections/selections/ of the gallery.\nThen run "
            "'photree gallery refresh'."
        )

    def test_name_too_long_asks_for_a_shorter_title(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.DATED_NAME_TOO_LONG,
            path=COLLECTION,
        )

        assert format_collection_refresh_error(error, CWD, CWD) == (
            "collections/events/2024/2024-07 - Summer: with its dates, the name "
            "would be over 255 bytes\n"
            "Shorten its title, then run 'photree gallery refresh'."
        )

    def test_collection_move_failed_lists_what_is_stranded(self) -> None:
        stranded = CWD / ".photree" / "staging" / "moving" / "x" / COLLECTION.name
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.COLLECTION_MOVE_FAILED,
            path=COLLECTION,
            target=CWD / "collections" / "events" / "2025" / "2025-07 - Summer",
            cause=FileExistsError(errno.EEXIST, "File exists"),
            stranded=((stranded, COLLECTION),),
        )

        failure = (
            "cannot rename collections/events/2024/2024-07 - Summer to "
            "collections/events/2025/2025-07 - Summer: File exists"
        )
        assert format_collection_refresh_error(error, CWD, CWD).split("\n")[:2] == [
            failure,
            (
                "  not moved back: .photree/staging/moving/x/2024-07 - Summer -> "
                "collections/events/2024/2024-07 - Summer"
            ),
        ]


class TestFormatBrowsableError:
    def test_regular_file(self) -> None:
        error = BrowsableRefreshError(
            BrowsableRefreshErrorKind.REGULAR_FILE,
            CWD / "browsable" / "notes.txt",
        )

        assert format_browsable_error(error, CWD, CWD) == (
            "browsable/ contains a regular file: browsable/notes.txt\n"
            "Expected only directories and symlinks. Remove the file (or "
            "browsable/), then run 'photree gallery refresh'."
        )

    def test_filesystem_error_says_the_tree_is_incomplete(self) -> None:
        error = BrowsableRefreshError(
            BrowsableRefreshErrorKind.FILESYSTEM_ERROR,
            CWD / "browsable",
            cause=PermissionError(errno.EACCES, "Permission denied"),
        )

        assert format_browsable_error(error, CWD, CWD) == (
            "cannot write browsable: Permission denied\n"
            "browsable/ is left incomplete. Fix the cause, then run "
            "'photree gallery refresh'."
        )

    def test_duplicate_album_id_names_every_album_and_the_fix(self) -> None:
        copy = ALBUM.with_name("2024-07-15 - Trip copy")
        error = BrowsableRefreshError(
            BrowsableRefreshErrorKind.DUPLICATE_ALBUM_ID,
            ALBUM,
            album_id=ALBUM_ID,
            albums=(ALBUM, copy),
        )

        assert format_browsable_error(error, CWD, CWD) == (
            "Duplicate album IDs found:\n"
            f"  {format_album_external_id(ALBUM_ID)}:\n"
            "    albums/2024/2024-07-14 - Trip\n"
            "    albums/2024/2024-07-15 - Trip copy\n"
            "\n"
            "Run 'photree albums fix --new-id --album-dir "
            '"albums/2024/2024-07-15 - Trip copy"\' to give new IDs to all but '
            "the first album of each ID.\n"
            "If collections or faces refer to another of them, name the others "
            "instead.\n"
            "Then run 'photree gallery refresh'."
        )

    def test_album_missing_metadata(self) -> None:
        error = BrowsableRefreshError(
            BrowsableRefreshErrorKind.ALBUM_MISSING_METADATA,
            ALBUM,
        )

        assert format_browsable_error(error, CWD, CWD) == (
            "album albums/2024/2024-07-14 - Trip: album metadata cannot be read\n"
            f"Run {ALBUM_CHECK} to investigate."
        )

    def test_album_unparseable_name(self) -> None:
        error = BrowsableRefreshError(
            BrowsableRefreshErrorKind.ALBUM_UNPARSEABLE_NAME,
            ALBUM,
        )

        assert format_browsable_error(error, CWD, CWD) == (
            "album albums/2024/2024-07-14 - Trip: name has no parseable date\n"
            f"Rename the album; run {ALBUM_CHECK} for details."
        )

    def test_collection_unreadable_metadata(self) -> None:
        error = BrowsableRefreshError(
            BrowsableRefreshErrorKind.COLLECTION_UNREADABLE_METADATA,
            COLLECTION,
        )

        assert format_browsable_error(error, CWD, CWD) == (
            "collection collections/events/2024/2024-07 - Summer: collection metadata "
            f"cannot be read\nRun {COLLECTION_CHECK} to investigate."
        )

    def test_duplicate_collection_id_names_every_collection_and_the_fix(
        self,
    ) -> None:
        copy = COLLECTION.with_name("2024-07 - Summer copy")
        error = BrowsableRefreshError(
            BrowsableRefreshErrorKind.DUPLICATE_COLLECTION_ID,
            COLLECTION,
            collection_id=COLLECTION_ID,
            collections=(COLLECTION, copy),
        )

        assert format_browsable_error(error, CWD, CWD) == (
            "Duplicate collection IDs found:\n"
            f"  {format_collection_external_id(COLLECTION_ID)}:\n"
            "    collections/events/2024/2024-07 - Summer\n"
            "    collections/events/2024/2024-07 - Summer copy\n"
            "A copied collection directory keeps its original's ID: keep one of "
            "them and remove the others, then run 'photree gallery refresh'."
        )

    def test_cycle_names_the_collection_by_its_external_id(self) -> None:
        error = BrowsableRefreshError(
            BrowsableRefreshErrorKind.CYCLE,
            COLLECTION,
            collection_id=COLLECTION_ID,
        )

        assert format_browsable_error(error, CWD, CWD) == (
            "cycle detected: collection collections/events/2024/2024-07 - Summer "
            f"({format_collection_external_id(COLLECTION_ID)}) contains itself "
            f"through its members\nRun {COLLECTION_CHECK} to investigate."
        )

    def test_link_collision_names_the_link_and_every_target(self) -> None:
        error = BrowsableRefreshError(
            BrowsableRefreshErrorKind.LINK_COLLISION,
            CWD / "browsable" / "public" / "Trip" / "main-jpg",
            targets=(
                CWD / "albums" / "a" / "Trip" / "main-jpg",
                CWD / "albums" / "b" / "Trip" / "main-jpg",
            ),
        )

        assert format_browsable_error(error, CWD, CWD) == (
            "browsable link browsable/public/Trip/main-jpg would point to more "
            "than one target:\n"
            "  albums/a/Trip/main-jpg\n"
            "  albums/b/Trip/main-jpg\n"
            "Two albums or collections share a name there: rename one of them, "
            "then run 'photree gallery refresh'."
        )


class TestFormatDanglingMembers:
    def test_lists_each_member_and_one_check_per_collection(self) -> None:
        members = (
            DanglingMember(COLLECTION, MemberType.ALBUM, ALBUM_ID),
            DanglingMember(COLLECTION, MemberType.IMAGE, MEDIA_ID),
        )

        assert format_dangling_members(members, CWD, CWD) == (
            "2 collection member(s) not found in the gallery (skipped):\n"
            "  collections/events/2024/2024-07 - Summer: album "
            f"{format_album_external_id(ALBUM_ID)}\n"
            "  collections/events/2024/2024-07 - Summer: image "
            f"{format_image_external_id(MEDIA_ID)}\n"
            "To investigate, run:\n"
            f"  {COLLECTION_CHECK}"
        )

    def test_id_that_is_not_a_uuid_is_shown_as_written(self) -> None:
        """Regression: formatting the ID raised, and hid which one was wrong."""
        members = (DanglingMember(COLLECTION, MemberType.ALBUM, AlbumId("not-a-uuid")),)

        assert format_dangling_members(members, CWD, CWD) == (
            "1 collection member(s) not found in the gallery (skipped):\n"
            "  collections/events/2024/2024-07 - Summer: album not-a-uuid\n"
            "To investigate, run:\n"
            f"  {COLLECTION_CHECK}"
        )


class TestGalleryFlagInSuggestions:
    def test_suggestions_name_the_gallery_when_run_from_outside_it(self) -> None:
        outside = Path("/home/me")
        error = BrowsableRefreshError(
            BrowsableRefreshErrorKind.CYCLE,
            COLLECTION,
            collection_id=COLLECTION_ID,
        )

        assert format_browsable_error(error, outside, CWD).endswith(
            "Run 'photree collection check --dir "
            '"/gallery/collections/events/2024/2024-07 - Summer" '
            '--gallery-dir "/gallery"\' to investigate.',
        )

    def test_refresh_suggestion_names_the_gallery_relative_to_cwd(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.DATED_NAME_TOO_LONG,
            path=COLLECTION,
        )

        assert format_collection_refresh_error(error, CWD.parent, CWD).endswith(
            "then run 'photree gallery refresh --gallery-dir \"gallery\"'.",
        )

    def test_suggestions_omit_the_gallery_when_run_inside_it(self) -> None:
        error = CollectionRefreshError(
            CollectionRefreshErrorKind.DATED_NAME_TOO_LONG,
            path=COLLECTION,
        )

        assert format_collection_refresh_error(error, CWD / "albums", CWD).endswith(
            "then run 'photree gallery refresh'.",
        )
