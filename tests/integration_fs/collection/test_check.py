from pathlib import Path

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
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
)
from tests.fakes import invoke_cli
from tests.testkit import (
    make_gallery,
    make_gallery_album,
    make_gallery_collection,
    write_file,
)


class TestCheckMemberExistence:
    def test_valid_album_member(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024-07 - July",
            albums=[album_id],
        )

        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert result.success

    def test_missing_album_member(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024-07 - July",
            albums=[generate_album_id()],
        )

        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert not result.success
        assert any(i.code == CollectionIssueCode.MISSING_ALBUM for i in result.issues)

    def test_missing_image_member(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024-07 - July",
            images=[generate_media_id()],
        )

        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert not result.success
        assert any(i.code == CollectionIssueCode.MISSING_IMAGE for i in result.issues)

    def test_valid_image_member(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album_dir, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        img_id = generate_media_id()
        save_media_metadata(
            album_dir,
            MediaMetadata(
                media_sources={
                    DEFAULT_MEDIA_SOURCE: MediaSourceMediaMetadata(
                        images={img_id: "0001"},
                    ),
                },
            ),
        )
        col_dir, _ = make_gallery_collection(gallery, "2024-07 - July", images=[img_id])

        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert result.success

    def test_missing_collection_member(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024-07 - July",
            collections=[generate_collection_id()],
        )

        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert not result.success
        assert any(
            i.code == CollectionIssueCode.MISSING_COLLECTION for i in result.issues
        )


class TestCheckDateCoverage:
    def test_album_within_range(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024-07 - July",
            albums=[album_id],
        )

        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert result.success

    def test_album_outside_range(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-08-01 - August Trip")
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024-07 - July",
            albums=[album_id],
        )

        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert not result.success
        assert any(
            i.code == CollectionIssueCode.DATE_NOT_COVERED for i in result.issues
        )

    def test_dateless_collection_skips_date_check(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir = gallery / "collections" / "Best Of"
        col_dir.mkdir(parents=True)
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.MANUAL,
                lifecycle=CollectionLifecycle.EXPLICIT,
                albums=[album_id],
            ),
        )

        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert result.success


class TestCheckCollectionConfig:
    def test_implicit_smart_passes(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024-07 - July",
            members=CollectionMembers.SMART,
            lifecycle=CollectionLifecycle.IMPLICIT,
            strategy=CollectionStrategy.ALBUM_SERIES,
        )
        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert result.success

    def test_implicit_manual_fails(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir = gallery / "collections" / "2024" / "2024-07 - July"
        col_dir.mkdir(parents=True)
        # Manually write invalid combination (bypassing validation)
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.MANUAL,
                lifecycle=CollectionLifecycle.IMPLICIT,
            ),
        )
        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert not result.success
        assert any(
            i.code == CollectionIssueCode.INVALID_COLLECTION_CONFIG
            for i in result.issues
        )


class TestCheckEmpty:
    def test_empty_collection_passes(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_gallery_collection(gallery, "2024-07 - July")

        lookup = build_gallery_lookup(gallery)
        result = check_collection(col_dir, lookup)
        assert result.success


def _setup_chapter(gallery: Path, year: str, name: str) -> tuple[Path, str]:
    col_dir = gallery / "collections" / year / name
    col_dir.mkdir(parents=True)
    cid = generate_collection_id()
    save_collection_metadata(
        col_dir,
        CollectionMetadata(
            id=cid,
            members=CollectionMembers.SMART,
            lifecycle=CollectionLifecycle.EXPLICIT,
            strategy=CollectionStrategy.CHAPTER,
        ),
    )
    return col_dir, cid


class TestCheckChapterOverlap:
    def test_overlap_across_year_directories_detected(self, tmp_path: Path) -> None:
        # Regression: chapters were only compared with siblings in the same
        # collections/YYYY/ directory, so these two never conflicted.
        gallery = make_gallery(tmp_path)
        montreal, _ = _setup_chapter(gallery, "2019", "2019--2022 - Montreal")
        _setup_chapter(gallery, "2021", "2021--2023 - Toronto")

        result = check_collection(montreal, build_gallery_lookup(gallery))

        assert [i.code for i in result.issues] == [
            CollectionIssueCode.CHAPTER_DATE_OVERLAP,
        ]

    def test_non_overlapping_chapters_pass(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        montreal, _ = _setup_chapter(gallery, "2019", "2019--2020 - Montreal")
        toronto, _ = _setup_chapter(gallery, "2021", "2021--2023 - Toronto")
        lookup = build_gallery_lookup(gallery)

        assert check_collection(montreal, lookup).success
        assert check_collection(toronto, lookup).success

    def test_chapters_sharing_one_boundary_day_overlap(self, tmp_path: Path) -> None:
        # Both ranges include 2019-06-30, so the life period is claimed twice.
        gallery = make_gallery(tmp_path)
        paris, _ = _setup_chapter(gallery, "2017", "2017-01-01--2019-06-30 - Paris")
        _setup_chapter(gallery, "2019", "2019-06-30--2022-12-31 - Montreal")

        result = check_collection(paris, build_gallery_lookup(gallery))

        assert [i.code for i in result.issues] == [
            CollectionIssueCode.CHAPTER_DATE_OVERLAP,
        ]

    def test_adjacent_chapters_pass(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        paris, _ = _setup_chapter(gallery, "2017", "2017-01-01--2019-06-29 - Paris")
        montreal, _ = _setup_chapter(
            gallery,
            "2019",
            "2019-06-30--2022-12-31 - Montreal",
        )
        lookup = build_gallery_lookup(gallery)

        assert check_collection(paris, lookup).success
        assert check_collection(montreal, lookup).success

    def test_date_range_collection_does_not_count_as_chapter(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        montreal, _ = _setup_chapter(gallery, "2019", "2019--2022 - Montreal")
        make_gallery_collection(
            gallery,
            "2020 - Year",
            members=CollectionMembers.SMART,
            strategy=CollectionStrategy.DATE_RANGE,
        )

        assert check_collection(montreal, build_gallery_lookup(gallery)).success


class TestCheckPrivateSmart:
    def test_non_private_members_reported(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-07-14 - Trip")
        _, sub_id = make_gallery_collection(gallery, "2024-08 - August")
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024 - Best Of [private]",
            members=CollectionMembers.SMART,
            strategy=CollectionStrategy.DATE_RANGE,
            albums=[album_id],
            collections=[sub_id],
        )

        result = check_collection(col_dir, build_gallery_lookup(gallery))

        assert [(i.code, i.member_id) for i in result.issues] == [
            (CollectionIssueCode.PRIVATE_SMART_HAS_NON_PRIVATE_ALBUM, album_id),
            (CollectionIssueCode.PRIVATE_SMART_HAS_NON_PRIVATE_COLLECTION, sub_id),
        ]

    def test_private_members_pass(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-07-14 - Trip [private]")
        _, sub_id = make_gallery_collection(gallery, "2024-08 - August [private]")
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024 - Best Of [private]",
            members=CollectionMembers.SMART,
            strategy=CollectionStrategy.DATE_RANGE,
            albums=[album_id],
            collections=[sub_id],
        )

        assert check_collection(col_dir, build_gallery_lookup(gallery)).success


class TestCheckInvalidMetadata:
    def test_corrupt_metadata_reported_not_crashing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_gallery_collection(gallery, "2024-07 - July")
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
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024-07 - July",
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
        col_dir, _ = make_gallery_collection(
            gallery,
            "2024-07 - July",
            albums=[album_id],
        )

        lookup = build_gallery_lookup(gallery)

        assert check_collection(col_dir, lookup).success
        assert lookup.unreadable_albums == (album_dir,)

    def test_collections_check_points_to_album_check(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        broken, _ = make_gallery_album(gallery, "2024-07-14 - Broken")
        (broken / ".photree" / "album.yaml").write_text("- nope\n", encoding="utf-8")
        make_gallery_collection(gallery, "2024-07 - July")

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
        a_dir, a_id = make_gallery_collection(gallery, "2024 - A")
        b_dir, b_id = make_gallery_collection(gallery, "2024 - B", collections=[a_id])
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
        col_dir, cid = make_gallery_collection(gallery, "2024 - A")
        _add_sub_collection(col_dir, cid)

        result = check_collection(col_dir, build_gallery_lookup(gallery))

        assert [i.code for i in result.issues] == [CollectionIssueCode.MEMBERSHIP_CYCLE]

    def test_longer_cycle_reported_only_on_its_members(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        b_dir, b_id = make_gallery_collection(gallery, "2024 - B")
        c_dir, c_id = make_gallery_collection(gallery, "2024 - C", collections=[b_id])
        _add_sub_collection(b_dir, c_id)
        a_dir, _ = make_gallery_collection(gallery, "2024 - A", collections=[b_id])
        lookup = build_gallery_lookup(gallery)

        assert check_collection(a_dir, lookup).success
        assert not check_collection(b_dir, lookup).success
        assert not check_collection(c_dir, lookup).success

    def test_nested_collections_pass(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, c_id = make_gallery_collection(gallery, "2024 - C")
        _, b_id = make_gallery_collection(gallery, "2024 - B", collections=[c_id])
        a_dir, _ = make_gallery_collection(
            gallery,
            "2024 - A",
            collections=[b_id, c_id],
        )

        assert check_collection(a_dir, build_gallery_lookup(gallery)).success


class TestCollectionCheckCmd:
    def test_missing_metadata_points_to_init(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir = gallery / "collections" / "2024" / "2024-07 - July"
        col_dir.mkdir(parents=True)

        result = invoke_cli(
            ["collection", "check", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "Run 'photree collection init --collection-dir" in result.output


class TestCheckCollectionName:
    def test_name_breaking_the_convention_is_an_issue(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_gallery_collection(gallery, "2024-13 - Foo [secret]")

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
        col_dir = gallery / "collections" / "Foo@Bar"
        col_dir.mkdir(parents=True)

        result = check_collection(col_dir, build_gallery_lookup(gallery))

        assert [i.code for i in result.issues] == [
            CollectionIssueCode.NAMING,
            CollectionIssueCode.NO_METADATA,
        ]

    def test_gallery_check_reports_the_name(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_collection(gallery, "2024 - Foo [secret]")

        result = invoke_cli(["gallery", "check", "--gallery-dir", str(gallery)])

        assert result.exit_code == 1, result.output
        assert 'name: tag "secret" is not allowed' in result.output
