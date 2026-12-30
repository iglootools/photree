from pathlib import Path

import pytest

from photree.album.id import generate_album_id, generate_media_id
from photree.album.naming import NamingIssueCode
from photree.album.store.media_metadata import (
    MediaMetadata,
    MediaSourceMediaMetadata,
    save_media_metadata,
)
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE
from photree.collection.check import (
    CollectionIssueCode,
    build_gallery_lookup,
    check_collection,
)
from photree.collection.id import generate_collection_id
from photree.collection.refresh import refresh_collections
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionMetadata,
    SelectionSubject,
    ThemeCategory,
)
from tests.fakes import invoke_cli
from tests.testkit import (
    make_collection,
    make_era,
    make_event,
    make_gallery,
    make_gallery_album,
    make_selection,
    make_theme,
    write_file,
)


def _codes(collection_dir: Path, gallery: Path) -> list[CollectionIssueCode]:
    result = check_collection(collection_dir, build_gallery_lookup(gallery))
    return [i.code for i in result.issues]


def _add_image(album_dir: Path) -> str:
    """Give the album one image, and return its ID."""
    image_id = generate_media_id()
    save_media_metadata(
        album_dir,
        MediaMetadata(
            media_sources={
                DEFAULT_MEDIA_SOURCE: MediaSourceMediaMetadata(
                    images={image_id: "0001"},
                ),
            },
        ),
    )
    return image_id


class TestCheckEvent:
    def test_dated_event_of_albums_and_events_passes(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, one = make_gallery_album(gallery, "2024-07-14 - One")
        _, two = make_gallery_album(gallery, "2024-07-16 - Two [private]")
        _, nested = make_event(gallery, "2024-07-14 - Hike", albums=[one])
        event, _ = make_event(
            gallery,
            "2024-07-14--2024-07-16 - Trip",
            albums=[two],
            collections=[nested],
        )

        assert _codes(event, gallery) == []

    @pytest.mark.parametrize("name", ["2024-07 - Empty", "Empty"])
    def test_empty_event_passes(self, tmp_path: Path, name: str) -> None:
        gallery = make_gallery(tmp_path)
        event, _ = make_event(gallery, name)

        assert _codes(event, gallery) == []

    def test_members_missing_from_the_gallery(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        event, _ = make_event(
            gallery,
            "Trip",
            albums=[generate_album_id()],
            collections=[generate_collection_id()],
        )

        assert _codes(event, gallery) == [
            CollectionIssueCode.MISSING_ALBUM,
            CollectionIssueCode.MISSING_COLLECTION,
        ]

    def test_media_and_selections_are_not_allowed(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album_dir, _ = make_gallery_album(gallery, "2024-07-14 - One")
        image = _add_image(album_dir)
        _, selection = make_selection(gallery, "Best")
        event, _ = make_event(
            gallery,
            "Trip",
            collections=[selection],
            images=[image],
        )

        result = check_collection(event, build_gallery_lookup(gallery))

        assert [(i.code, i.member_id) for i in result.issues] == [
            (CollectionIssueCode.MEMBER_NOT_ALLOWED, selection),
            (CollectionIssueCode.MEMBER_NOT_ALLOWED, image),
        ]

    def test_album_in_two_events_is_reported_on_both(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-14 - One")
        first, _ = make_event(gallery, "2024-07-14 - A", albums=[album])
        second, _ = make_event(gallery, "2024-07-14 - B", albums=[album])
        lookup = build_gallery_lookup(gallery)

        assert [
            (i.code, i.member_id, i.other_event)
            for event in (first, second)
            for i in check_collection(event, lookup).issues
        ] == [
            (CollectionIssueCode.IN_ANOTHER_EVENT, album, "2024-07-14 - B"),
            (CollectionIssueCode.IN_ANOTHER_EVENT, album, "2024-07-14 - A"),
        ]

    @pytest.mark.parametrize(
        ("name", "event_date"),
        [("2024-08 - Trip", "2024-08"), ("2024 - Trip", "2024"), ("Trip", None)],
    )
    def test_date_differing_from_the_members(
        self,
        tmp_path: Path,
        name: str,
        event_date: str | None,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-14 - One")
        event, _ = make_event(gallery, name, albums=[album])

        result = check_collection(event, build_gallery_lookup(gallery))

        assert [(i.code, i.name_date, i.expected_date) for i in result.issues] == [
            (CollectionIssueCode.EVENT_DATE_DIFFERS, event_date, "2024-07-14"),
        ]


class TestCheckSelection:
    def test_selection_of_media_passes(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album_dir, _ = make_gallery_album(gallery, "2024-07-14 - One")
        selection, _ = make_selection(gallery, "Best", images=[_add_image(album_dir)])

        assert _codes(selection, gallery) == []

    def test_missing_media(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        selection, _ = make_selection(
            gallery,
            "Best",
            images=[generate_media_id()],
            videos=[generate_media_id()],
        )

        assert _codes(selection, gallery) == [
            CollectionIssueCode.MISSING_IMAGE,
            CollectionIssueCode.MISSING_VIDEO,
        ]

    def test_may_hold_albums_and_events_even_private(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, lake = make_gallery_album(gallery, "2024-07-14 - Lake")
        _, home = make_gallery_album(gallery, "2024-07-15 - Home [private]")
        _, trip = make_event(gallery, "2024-07-14 - Trip", albums=[lake])
        selection, _ = make_selection(
            gallery,
            "Best",
            albums=[lake, home],
            collections=[trip],
        )

        assert _codes(selection, gallery) == []

    def test_missing_album_and_event(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        selection, _ = make_selection(
            gallery,
            "Best",
            albums=[generate_album_id()],
            collections=[generate_collection_id()],
        )

        assert set(_codes(selection, gallery)) == {
            CollectionIssueCode.MISSING_ALBUM,
            CollectionIssueCode.MISSING_COLLECTION,
        }

    @pytest.mark.parametrize(
        ("name", "codes"),
        [
            ("Best", [CollectionIssueCode.PUBLIC_SELECTION_HAS_PRIVATE_MEDIA]),
            ("Best [private]", []),
        ],
    )
    def test_private_media_needs_a_private_selection(
        self,
        tmp_path: Path,
        name: str,
        codes: list[CollectionIssueCode],
    ) -> None:
        gallery = make_gallery(tmp_path)
        album_dir, _ = make_gallery_album(gallery, "2024-07-14 - One [private]")
        selection, _ = make_selection(gallery, name, images=[_add_image(album_dir)])

        assert _codes(selection, gallery) == codes


class TestCheckEra:
    def test_refreshed_era_passes_until_an_album_joins_it(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - One")
        make_event(gallery, "2024-08 - Planned")
        era = make_era(gallery, "Lisbon", periods=["2024"])
        refresh_collections(gallery)
        assert _codes(era, gallery) == []

        make_gallery_album(gallery, "2024-07-15 - Two")

        assert _codes(era, gallery) == [CollectionIssueCode.ERA_OUT_OF_DATE]

    def test_era_without_settings(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        era, _ = make_collection(gallery / "collections" / "eras", "Lisbon")

        assert _codes(era, gallery) == [CollectionIssueCode.INCOMPLETE_ERA]

    @pytest.mark.parametrize(
        ("name", "name_date"),
        [("Lisbon", None), ("2023 - Lisbon", "2023")],
    )
    def test_era_not_named_after_its_periods(
        self,
        tmp_path: Path,
        name: str,
        name_date: str | None,
    ) -> None:
        gallery = make_gallery(tmp_path)
        era = make_era(gallery, "Lisbon", periods=["2023-07--"])
        era = era.rename(era.with_name(name))

        result = check_collection(era, build_gallery_lookup(gallery))

        assert [(i.code, i.name_date, i.expected_date) for i in result.issues] == [
            (CollectionIssueCode.ERA_DATE_DIFFERS, name_date, "2023--"),
        ]


class TestCheckTheme:
    def test_refreshed_theme_passes_until_an_album_matches(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        theme = make_theme(gallery, "Rides", activities=["cycling"])
        refresh_collections(gallery)
        assert _codes(theme, gallery) == []

        make_gallery_album(
            gallery,
            "2024-07-14 - Night ride",
            activities=["cycling"],
        )

        assert _codes(theme, gallery) == [CollectionIssueCode.THEME_OUT_OF_DATE]

    def test_theme_that_lists_an_album_by_hand(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-16 - Repairs")
        theme = make_theme(gallery, "Rides", activities=["cycling"])
        refresh_collections(gallery)
        metadata = load_collection_metadata(theme)
        assert metadata is not None
        save_collection_metadata(
            theme,
            metadata.model_copy(update={"albums": [album]}),
        )

        assert _codes(theme, gallery) == [CollectionIssueCode.MEMBER_NOT_ALLOWED]

    def test_theme_without_a_filter(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        theme = make_theme(gallery, "Rides")
        metadata = load_collection_metadata(theme)
        assert metadata is not None
        save_collection_metadata(theme, metadata.model_copy(update={"filter": None}))
        refresh_collections(gallery)

        assert _codes(theme, gallery) == [CollectionIssueCode.THEME_WITHOUT_FILTER]

    def test_theme_in_no_category(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        theme = make_theme(gallery, "Rides")
        refresh_collections(gallery)
        misplaced = theme.rename(theme.parent.parent / "Rides")

        assert _codes(misplaced, gallery) == [CollectionIssueCode.NO_CATEGORY]

    def test_two_themes_of_one_name(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        theme = make_theme(gallery, "Rides")
        make_theme(gallery, "Rides", category=ThemeCategory.PEOPLE)
        refresh_collections(gallery)

        [issue] = check_collection(theme, build_gallery_lookup(gallery)).issues

        assert issue.code is CollectionIssueCode.THEME_NAME_TAKEN
        assert issue.other_theme == "People/Rides"


class TestCheckSubject:
    @pytest.mark.parametrize(
        ("period", "codes"),
        [
            (None, []),
            ("Summer", []),
            ("Winter", [CollectionIssueCode.MISSING_SUBJECT_PERIOD]),
        ],
    )
    def test_selection_of_a_period_the_era_has(
        self,
        tmp_path: Path,
        period: str | None,
        codes: list[CollectionIssueCode],
    ) -> None:
        gallery = make_gallery(tmp_path)
        era = make_era(gallery, "Lisbon", periods=["2024 - Summer"])
        metadata = load_collection_metadata(era)
        assert metadata is not None
        selection = _selection_of(gallery, metadata.id, period)

        assert _codes(selection, gallery) == codes

    def test_selection_of_nothing_in_the_gallery(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        selection = _selection_of(gallery, "gone")

        assert _codes(selection, gallery) == [CollectionIssueCode.MISSING_SUBJECT]


def _selection_of(gallery: Path, subject: str, period: str | None = None) -> Path:
    selection, selection_id = make_selection(gallery, "Best")
    save_collection_metadata(
        selection,
        CollectionMetadata(
            id=selection_id,
            of=SelectionSubject(collection=subject, period=period),
        ),
    )
    return selection


class TestCheckKind:
    def test_collection_in_no_kinds_directory(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        old, _ = make_collection(gallery / "collections" / "2024", "2024 - Trip")

        assert _codes(old, gallery) == [CollectionIssueCode.NO_KIND]


class TestCheckInvalidMetadata:
    def test_corrupt_metadata_reported_not_crashing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_event(gallery, "2024-07 - July")
        (col_dir / ".photree" / "collection.yaml").write_text(
            "- not a mapping\n",
            encoding="utf-8",
        )

        result = check_collection(col_dir, build_gallery_lookup(gallery))

        assert [i.code for i in result.issues] == [CollectionIssueCode.INVALID_METADATA]


class TestCheckUnreadableAlbum:
    def test_corrupt_album_metadata_does_not_abort_the_check(
        self,
        tmp_path: Path,
    ) -> None:
        # Regression: one corrupt album.yaml stopped every collection check.
        gallery = make_gallery(tmp_path)
        broken, _ = make_gallery_album(gallery, "2024-07-14 - Broken")
        (broken / ".photree" / "album.yaml").write_text("- nope\n", encoding="utf-8")
        _, album_id = make_gallery_album(gallery, "2024-07-20 - Fine")
        col_dir, _ = make_event(
            gallery,
            "2024-07-20 - Trip",
            albums=[album_id],
        )

        lookup = build_gallery_lookup(gallery)

        assert check_collection(col_dir, lookup).success
        assert lookup.unreadable_albums == (broken,)

    def test_corrupt_media_metadata_keeps_the_album_known(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album_dir, album_id = make_gallery_album(gallery, "2024-07-14 - Trip")
        write_file(album_dir / ".photree" / "media-ids" / "main.yaml", "- nope\n")
        col_dir, _ = make_event(
            gallery,
            "2024-07-14 - Trip",
            albums=[album_id],
        )

        lookup = build_gallery_lookup(gallery)

        assert check_collection(col_dir, lookup).success
        assert lookup.unreadable_albums == (album_dir,)

    def test_collections_check_points_to_album_check(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        broken, _ = make_gallery_album(gallery, "2024-07-14 - Broken")
        (broken / ".photree" / "album.yaml").write_text("- nope\n", encoding="utf-8")
        make_event(gallery, "2024-07 - July")

        result = invoke_cli(["collections", "check", "-g", str(gallery)])

        assert result.exit_code == 0, result.output
        assert "cannot read the metadata of album" in result.output
        assert "Run 'photree album check --album-dir" in result.output


def _add_sub_collection(col_dir: Path, sub_id: str) -> None:
    metadata = load_collection_metadata(col_dir)
    assert metadata is not None
    save_collection_metadata(
        col_dir,
        metadata.model_copy(update={"collections": [*metadata.collections, sub_id]}),
    )


class TestCheckMembershipCycle:
    def test_mutual_members_reported_on_both(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        a_dir, a_id = make_event(gallery, "2024 - A")
        b_dir, b_id = make_event(gallery, "2024 - B", collections=[a_id])
        _add_sub_collection(a_dir, b_id)
        lookup = build_gallery_lookup(gallery)

        assert [
            (i.code, i.member_id) for i in check_collection(a_dir, lookup).issues
        ] == [(CollectionIssueCode.MEMBERSHIP_CYCLE, b_id)]
        assert [
            (i.code, i.member_id) for i in check_collection(b_dir, lookup).issues
        ] == [(CollectionIssueCode.MEMBERSHIP_CYCLE, a_id)]

    def test_self_membership_reported(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, cid = make_event(gallery, "2024 - A")
        _add_sub_collection(col_dir, cid)

        result = check_collection(col_dir, build_gallery_lookup(gallery))

        assert [i.code for i in result.issues] == [CollectionIssueCode.MEMBERSHIP_CYCLE]

    def test_longer_cycle_reported_only_on_its_members(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        b_dir, b_id = make_event(gallery, "2024 - B")
        c_dir, c_id = make_event(gallery, "2024 - C", collections=[b_id])
        _add_sub_collection(b_dir, c_id)
        a_dir, _ = make_event(gallery, "2024 - A", collections=[b_id])
        lookup = build_gallery_lookup(gallery)

        assert {
            event.name: [
                i.member_id
                for i in check_collection(event, lookup).issues
                if i.code is CollectionIssueCode.MEMBERSHIP_CYCLE
            ]
            for event in (a_dir, b_dir, c_dir)
        } == {"2024 - A": [], "2024 - B": [c_id], "2024 - C": [b_id]}


class TestCollectionCheckCmd:
    def test_missing_metadata_points_to_init(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir = gallery / "collections" / "events" / "2024" / "2024-07 - July"
        col_dir.mkdir(parents=True)

        result = invoke_cli(
            ["collection", "check", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "Run 'photree collection init --collection-dir" in result.output


class TestCheckCollectionName:
    def test_name_breaking_the_convention_is_an_issue(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_event(gallery, "2024-13 - Foo [secret]")

        result = check_collection(col_dir, build_gallery_lookup(gallery))

        assert [
            (i.code, i.naming_issue.code)
            for i in result.issues
            if i.naming_issue is not None
        ] == [
            (CollectionIssueCode.NAMING, NamingIssueCode.INVALID_TAG),
            (CollectionIssueCode.NAMING, NamingIssueCode.INVALID_DATE),
            (CollectionIssueCode.NAMING, NamingIssueCode.NON_CANONICAL_SPACING),
        ]

    def test_name_is_checked_without_metadata(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir = gallery / "collections" / "events" / "Foo@Bar"
        col_dir.mkdir(parents=True)

        result = check_collection(col_dir, build_gallery_lookup(gallery))

        assert [i.code for i in result.issues] == [
            CollectionIssueCode.NAMING,
            CollectionIssueCode.NO_METADATA,
        ]

    def test_gallery_check_reports_the_name(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_event(gallery, "2024 - Foo [secret]")

        result = invoke_cli(["gallery", "check", "--gallery-dir", str(gallery)])

        assert result.exit_code == 1, result.output
        assert 'name: tag "secret" is not allowed' in result.output
