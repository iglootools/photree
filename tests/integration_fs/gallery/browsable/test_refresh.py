import os
from datetime import timedelta
from pathlib import Path

import pytest

from photree.album.id import generate_album_id, generate_media_id
from photree.album.people.groups import people_groups_path
from photree.album.people.register import people_path
from photree.album.store.media_metadata import (
    MediaMetadata,
    MediaSourceMediaMetadata,
    save_media_metadata,
)
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE, MediaSourceName
from photree.album.store.metadata import save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.collection.id import generate_collection_id
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionMetadata,
    MemberType,
)
from photree.foundation.ids import AlbumId
from photree.foundation.layout import BROWSABLE_DIR
from photree.gallery.browsable.refresh import (
    BrowsablePlan,
    BrowsableRefreshError,
    BrowsableRefreshErrorKind,
    BrowsableRefreshResult,
    DanglingMember,
    plan_browsable,
    refresh_browsable,
)
from photree.gallery.people.register import add_person, plan_person
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from tests.testkit import (
    HIKE_START,
    make_era,
    make_event,
    make_gallery,
    make_gps_track,
    make_selection,
    write_file,
)


def _setup_album(
    gallery: Path,
    name: str,
    *,
    private: bool = False,
) -> tuple[Path, AlbumId]:
    tag = " [private]" if private else ""
    full_name = f"{name}{tag}"
    album_dir = gallery / "albums" / "2024" / full_name
    write_file(album_dir / "ios-main" / "orig-img" / "IMG_0001.HEIC")
    (album_dir / "main-img").mkdir(parents=True, exist_ok=True)
    (album_dir / "main-jpg").mkdir(parents=True, exist_ok=True)
    write_file(album_dir / "main-jpg" / "IMG_0001.jpg")
    (album_dir / "main-vid").mkdir(parents=True, exist_ok=True)
    aid = generate_album_id()
    save_album_metadata(album_dir, AlbumMetadata(id=aid))
    return album_dir, aid


class TestBrowsableRefreshAlbums:
    def test_renders_public_album(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _setup_album(gallery, "2024-07-14 - Trip")

        result = refresh_browsable(gallery)
        assert result.success
        assert result.albums_rendered == 1
        assert result.symlinks_created > 0

        album_browsable = (
            gallery
            / BROWSABLE_DIR
            / "public"
            / "timeline"
            / "2024"
            / "2024-07-14 - Trip"
        )
        assert (album_browsable / "main-jpg").is_symlink()
        assert (album_browsable / "main-vid").is_symlink()
        assert not (album_browsable / "main-img").exists()

    def test_renders_private_album_under_private(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _setup_album(gallery, "2024-07-14 - Secret", private=True)

        result = refresh_browsable(gallery)
        assert result.success

        private_album = (
            gallery
            / BROWSABLE_DIR
            / "private"
            / "timeline"
            / "2024"
            / "2024-07-14 - Secret [private]"
        )
        assert (private_album / "main-jpg").is_symlink()

        public_path = gallery / BROWSABLE_DIR / "public"
        assert not public_path.exists()

    def test_symlinks_are_relative(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _setup_album(gallery, "2024-07-14 - Trip")

        refresh_browsable(gallery)

        link = (
            gallery
            / BROWSABLE_DIR
            / "public"
            / "timeline"
            / "2024"
            / "2024-07-14 - Trip"
            / "main-jpg"
        )
        target = link.resolve()
        assert target.name == "main-jpg"
        assert "albums" in str(target)


class TestBrowsableRefreshCollections:
    def test_renders_collection_with_album_members(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, aid = _setup_album(gallery, "2024-07-14 - Trip")

        col_dir = gallery / "collections" / "events" / "2024" / "2024-07 - Summer"
        col_dir.mkdir(parents=True)
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                albums=[aid],
            ),
        )

        result = refresh_browsable(gallery)
        assert result.success
        assert result.collections_rendered == 1

        col_browsable = (
            gallery
            / BROWSABLE_DIR
            / "public"
            / "timeline"
            / "2024"
            / "2024-07 - Summer"
        )
        assert (col_browsable / "2024-07-14 - Trip" / "main-jpg").is_symlink()

    def test_renders_event_without_a_date_as_undated(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, aid = _setup_album(gallery, "2024-07-14 - Trip")

        col_dir = gallery / "collections" / "events" / "Best of All Time"
        col_dir.mkdir(parents=True)
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                albums=[aid],
            ),
        )

        result = refresh_browsable(gallery)
        assert result.success

        col_browsable = (
            gallery
            / BROWSABLE_DIR
            / "public"
            / "timeline"
            / "undated"
            / "Best of All Time"
        )
        assert (col_browsable / "2024-07-14 - Trip" / "main-jpg").is_symlink()


def _tree(gallery: Path, half: str) -> list[str]:
    """Return what holds the links of a half of the tree: albums and selections."""
    root = gallery / BROWSABLE_DIR / half
    return sorted(
        {str(p.parent.relative_to(root)) for p in root.rglob("*") if p.is_symlink()},
    )


class TestBrowsableRefreshTree:
    def test_shows_an_album_on_the_timeline_in_its_event_and_in_its_era(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _, lake = _setup_album(gallery, "2024-07-14 - Trip to Lisbon - Lake")
        _, home = _setup_album(gallery, "2024-08-01 - Home")
        _, trip = make_event(
            gallery,
            "2024-07-14 - Trip to Lisbon",
            albums=[lake],
        )
        era = make_era(gallery, "Oslo", periods=["2024"])
        metadata = load_collection_metadata(era)
        assert metadata is not None
        save_collection_metadata(
            era,
            metadata.model_copy(update={"albums": [home], "collections": [trip]}),
        )

        assert refresh_browsable(gallery).success

        assert _tree(gallery, "public") == [
            "eras/home/2024 - Oslo/2024/2024-07-14 - Trip to Lisbon/2024-07-14 - Lake",
            "eras/home/2024 - Oslo/2024/2024-08-01 - Home",
            "events/1-day/2024-07-14 - Trip to Lisbon/2024-07-14 - Lake",
            "timeline/2024/2024-07-14 - Trip to Lisbon/2024-07-14 - Lake",
            "timeline/2024/2024-08-01 - Home",
        ]
        assert _tree(gallery, "private") == []

    def test_private_album_of_a_public_event_is_only_in_the_private_half(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        ids = [
            _setup_album(gallery, album)[1]
            for album in ("2024-07-14 - Lake", "2024-07-15 - Party [private]")
        ]
        event = "2024-07-14--2024-07-15 - Trip"
        make_event(gallery, event, albums=ids)

        assert refresh_browsable(gallery).success

        assert {half: _tree(gallery, half) for half in ("public", "private")} == {
            "public": [
                f"events/2-to-6-days/{event}/2024-07-14 - Lake",
                f"timeline/2024/{event}/2024-07-14 - Lake",
            ],
            "private": [
                f"events/2-to-6-days/{event}/2024-07-15 - Party [private]",
                f"timeline/2024/{event}/2024-07-15 - Party [private]",
            ],
        }

    def test_gps_tracks_are_as_private_as_the_album_that_links_to_them(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        (lake, lake_track), (hills, hills_track), (home, home_track) = (
            make_gps_track(gallery, HIKE_START + timedelta(hours=hours))
            for hours in (0, 2, 9)
        )
        [recording] = hills_track.recordings
        links = {
            "2024-07-14 - Day out": (
                format_gps_track_external_id(lake_track.id),
                format_gps_recording_external_id(recording),
                "gps-track_unknown",
            ),
            "2024-07-14 - Party [private]": (
                format_gps_track_external_id(home_track.id),
            ),
        }
        ids = []
        for name, tracks in links.items():
            album, album_id = _setup_album(gallery, name)
            write_file(
                album / ".photree/curated/activities.yaml",
                "recorded:\n" + "".join(f"  - gps-track: {t}\n" for t in tracks),
            )
            ids.append(album_id)
        make_event(gallery, "2024-07-14 - Trip", albums=ids)

        assert refresh_browsable(gallery).success

        def shown(half: str) -> dict[str, Path]:
            event = gallery / BROWSABLE_DIR / half / "timeline/2024/2024-07-14 - Trip"
            return {p.name: p.resolve() for p in (event / "gps-tracks").iterdir()}

        assert shown("public") == {
            hills.name: hills.resolve(),
            lake.name: lake.resolve(),
        }
        assert shown("private") == {home.name: home.resolve()}

    @pytest.mark.parametrize(
        ("selection", "public"),
        [
            ("Best", ["2024-07-14 - Lake - main - IMG_0001.jpg"]),
            # A private selection hides even what is public elsewhere.
            ("Best [private]", []),
        ],
    )
    def test_selection_shows_private_media_in_the_private_half_only(
        self,
        tmp_path: Path,
        selection: str,
        public: list[str],
    ) -> None:
        gallery = make_gallery(tmp_path)
        media = {}
        albums = {}
        for name in (
            "2024-07-14 - Lake",
            "2024-07-15 - Party",
            "2024-07-16 - Home [private]",
        ):
            album_dir, albums[name] = _setup_album(gallery, name)
            media[name] = generate_media_id()
            save_media_metadata(
                album_dir,
                MediaMetadata(
                    media_sources={
                        DEFAULT_MEDIA_SOURCE: MediaSourceMediaMetadata(
                            images={media[name]: "0001"},
                        ),
                    },
                ),
            )
        make_event(
            gallery,
            "2024-07-15 - Night [private]",
            albums=[albums["2024-07-15 - Party"]],
        )
        make_selection(gallery, selection, images=list(media.values()))

        assert refresh_browsable(gallery).success

        selections = {
            half: sorted(
                p.name
                for p in (gallery / BROWSABLE_DIR / half / "selections").glob(
                    "*/images/*",
                )
            )
            for half in ("public", "private")
        }
        assert selections == {
            "public": public,
            "private": sorted(
                {f"{name} - main - IMG_0001.jpg" for name in media} - set(public),
            ),
        }


class TestBrowsableRefreshPeople:
    def test_shows_the_albums_of_each_person_and_group(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        lake, _ = _setup_album(gallery, "2024-07-14 - Lake")
        _setup_album(gallery, "2024-07-15 - Peak")
        plan = plan_person(gallery, "Ada Lind")
        add_person(gallery, plan)
        bo = plan_person(gallery, "Bo")
        add_person(gallery, bo)
        both = f"{plan.person.id}, {bo.person.id}"
        write_file(
            people_path(lake),
            f"people:\n- person: {plan.person.id}\n- person: person_gone\n",
        )
        write_file(
            people_groups_path(gallery),
            "groups:\n"
            f"- {{name: Us, at-least: 1, people: [{plan.person.id}]}}\n"
            f"- {{name: Pair, at-least: 2, people: [{both}]}}\n",
        )

        assert refresh_browsable(gallery).success

        assert [p for p in _tree(gallery, "public") if p.startswith("themes")] == [
            "themes/People/By group member/Pair/2024/2024-07-14 - Lake",
            "themes/People/By group member/Us/2024/2024-07-14 - Lake",
            "themes/People/By group/Us/2024/2024-07-14 - Lake",
            "themes/People/By person/Ada Lind/2024/2024-07-14 - Lake",
        ]

    def test_an_invalid_file_leaves_the_previous_tree(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        lake, _ = _setup_album(gallery, "2024-07-14 - Lake")
        assert refresh_browsable(gallery).success
        before = _tree(gallery, "public")
        paths = [people_path(gallery), people_groups_path(gallery), people_path(lake)]
        for path in paths:
            write_file(path, "people: [Ada]\ngroups: [Us]\n")

        result = refresh_browsable(gallery)

        assert [(e.kind, e.path) for e in result.errors] == [
            (BrowsableRefreshErrorKind.UNREADABLE_PEOPLE, path) for path in paths
        ]
        assert _tree(gallery, "public") == before


class TestBrowsableRefreshPrivateMembers:
    def test_public_half_shows_nothing_private_of_a_public_event(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        ids = [
            _setup_album(gallery, album)[1]
            for album in ("2024-07-14 - Lake", "2024-07-15 - Party [private]")
        ]
        _, nested = make_event(gallery, "2024-07-15 - Night [private]")
        make_event(gallery, "2024-07 - Trip", albums=ids, collections=[nested])

        assert refresh_browsable(gallery).success

        shown = {p.name for p in (gallery / BROWSABLE_DIR / "public").rglob("*")}
        assert "2024-07-14 - Lake" in shown
        assert not [name for name in shown if "[private]" in name]


class TestBrowsableRefreshCycleDetection:
    def test_detects_cycle(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)

        cid_a = generate_collection_id()
        cid_b = generate_collection_id()

        col_a = gallery / "collections" / "events" / "2024" / "2024 - A"
        col_a.mkdir(parents=True)
        save_collection_metadata(
            col_a,
            CollectionMetadata(
                id=cid_a,
                collections=[cid_b],
            ),
        )

        col_b = gallery / "collections" / "events" / "2024" / "2024 - B"
        col_b.mkdir(parents=True)
        save_collection_metadata(
            col_b,
            CollectionMetadata(
                id=cid_b,
                collections=[cid_a],
            ),
        )

        result = refresh_browsable(gallery)
        assert not result.success
        assert [e.kind for e in result.errors] == [
            BrowsableRefreshErrorKind.CYCLE,
            BrowsableRefreshErrorKind.CYCLE,
        ]


class TestBrowsableRefreshSafetyCheck:
    def test_rejects_dir_with_regular_files(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        browsable = gallery / BROWSABLE_DIR
        browsable.mkdir()
        (browsable / "regular_file.txt").write_text("danger")

        result = refresh_browsable(gallery)
        assert not result.success
        assert result.errors == (
            BrowsableRefreshError(
                BrowsableRefreshErrorKind.REGULAR_FILE,
                browsable / "regular_file.txt",
            ),
        )

    def test_replaces_a_tree_finder_wrote_in(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        shown = gallery / BROWSABLE_DIR / "public"
        shown.mkdir(parents=True)
        (shown / ".DS_Store").write_bytes(b"view settings")

        result = refresh_browsable(gallery)

        assert result.success
        assert not (shown / ".DS_Store").exists()

    def test_allows_empty_dir(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        (gallery / BROWSABLE_DIR).mkdir()

        result = refresh_browsable(gallery)
        assert result.success


def _dry_run(gallery: Path) -> BrowsableRefreshResult:
    """Return what a dry run reports: the plan's result."""
    match plan_browsable(gallery):
        case BrowsablePlan() as plan:
            return plan.result()
        case refused:
            return refused


class TestBrowsableRefreshDryRun:
    def test_dry_run_does_not_create_browsable(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _setup_album(gallery, "2024-07-14 - Trip")

        result = _dry_run(gallery)
        assert result.success
        assert result.albums_rendered == 1
        assert not (gallery / BROWSABLE_DIR).exists()

    def test_dry_run_reports_the_errors_the_real_run_reports(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: a dry run dropped cycle errors and reported success."""
        gallery = make_gallery(tmp_path)
        col_a, cid_a = make_event(gallery, "2024 - A")
        _, cid_b = make_event(gallery, "2024 - B", collections=[cid_a])
        save_collection_metadata(
            col_a,
            CollectionMetadata(
                id=cid_a,
                collections=[cid_b],
            ),
        )

        dry = _dry_run(gallery)

        assert refresh_browsable(gallery) == dry
        assert [e.kind for e in dry.errors] == [
            BrowsableRefreshErrorKind.CYCLE,
            BrowsableRefreshErrorKind.CYCLE,
        ]


class TestBrowsableRefreshMediaMembers:
    def test_std_source_with_img_prefixed_files_is_keyed_by_stem(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: std media named IMG_* was matched by the iOS digit rule."""
        gallery = make_gallery(tmp_path)
        album_dir = gallery / "albums" / "2024" / "2024-07-14 - Camera"
        write_file(album_dir / "std-cam" / "orig-img" / "IMG_1234.JPG")
        write_file(album_dir / "cam-jpg" / "IMG_1234.jpg")
        # Same digits, different stem: must not be linked for key IMG_1234.
        write_file(album_dir / "cam-jpg" / "IMG_1234-copy.jpg")
        save_album_metadata(album_dir, AlbumMetadata(id=generate_album_id()))
        image_id = generate_media_id()
        save_media_metadata(
            album_dir,
            MediaMetadata(
                media_sources={
                    MediaSourceName("cam"): MediaSourceMediaMetadata(
                        images={image_id: "IMG_1234"},
                    ),
                },
            ),
        )
        make_selection(gallery, "2024-07 - Picks", images=[image_id])

        result = refresh_browsable(gallery)

        assert result.success
        images_dir = (
            gallery
            / BROWSABLE_DIR
            / "public"
            / "selections"
            / "2024-07 - Picks"
            / "images"
        )
        assert sorted(p.name for p in images_dir.iterdir()) == [
            "2024-07-14 - Camera - cam - IMG_1234.jpg",
        ]

    def test_selections_picking_from_one_album_each_link_their_own_files(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album_dir = gallery / "albums" / "2024" / "2024-07-14 - Trip"
        write_file(album_dir / "ios-main" / "orig-img" / "IMG_0001.HEIC")
        for name in ("IMG_0001.jpg", "IMG_E0001.jpg", "IMG_0002.jpg", "IMG_0003.jpg"):
            write_file(album_dir / "main-jpg" / name)
        save_album_metadata(album_dir, AlbumMetadata(id=generate_album_id()))
        ids = {key: generate_media_id() for key in ("0001", "0002", "0003")}
        save_media_metadata(
            album_dir,
            MediaMetadata(
                media_sources={
                    DEFAULT_MEDIA_SOURCE: MediaSourceMediaMetadata(
                        images={mid: key for key, mid in ids.items()},
                    ),
                },
            ),
        )
        make_selection(gallery, "2024-07 - Picks", images=[ids["0001"], ids["0003"]])
        make_selection(gallery, "2024-07 - Best", images=[ids["0002"]])

        result = refresh_browsable(gallery)

        assert result.success
        selections = gallery / BROWSABLE_DIR / "public" / "selections"
        assert {
            name: sorted(p.name for p in (selections / name / "images").iterdir())
            for name in ("2024-07 - Picks", "2024-07 - Best")
        } == {
            "2024-07 - Picks": [
                "2024-07-14 - Trip - main - IMG_0001.jpg",
                "2024-07-14 - Trip - main - IMG_0003.jpg",
                "2024-07-14 - Trip - main - IMG_E0001.jpg",
            ],
            "2024-07 - Best": ["2024-07-14 - Trip - main - IMG_0002.jpg"],
        }


class TestBrowsableRefreshDanglingMembers:
    def test_reports_unknown_member_ids(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, aid = _setup_album(gallery, "2024-07-14 - Trip")
        missing_album = generate_album_id()
        missing_image = generate_media_id()
        col_dir, _ = make_event(
            gallery,
            "2024-07 - Summer",
            albums=[aid, missing_album],
            images=[missing_image],
        )

        result = refresh_browsable(gallery)

        assert result.success
        assert result.dangling_members == (
            DanglingMember(col_dir, MemberType.ALBUM, missing_album),
            DanglingMember(col_dir, MemberType.IMAGE, missing_image),
        )


class TestBrowsableRefreshScanErrors:
    def test_unreadable_collection_metadata_aborts(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _setup_album(gallery, "2024-07-14 - Trip")
        assert refresh_browsable(gallery).success
        col_dir = gallery / "collections" / "Broken"
        write_file(col_dir / ".photree" / "collection.yaml", "")

        assert not refresh_browsable(gallery).success
        # The previous render survives: nothing is removed before the scan passes.
        assert (gallery / BROWSABLE_DIR / "public" / "timeline").is_dir()

    def test_unreadable_collection_reports_its_path(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir = gallery / "collections" / "Broken"
        write_file(col_dir / ".photree" / "collection.yaml", "")

        result = refresh_browsable(gallery)

        assert result.errors == (
            BrowsableRefreshError(
                BrowsableRefreshErrorKind.COLLECTION_UNREADABLE_METADATA,
                col_dir,
            ),
        )


class TestBrowsableRefreshDuplicateAlbumIds:
    def test_albums_sharing_an_id_abort_before_removing_anything(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: only the last album was rendered, and the refresh passed."""
        gallery = make_gallery(tmp_path)
        album_dir, aid = _setup_album(gallery, "2024-07-14 - Trip")
        assert refresh_browsable(gallery).success
        copy, _ = _setup_album(gallery, "2024-07-15 - Trip copy")
        save_album_metadata(copy, AlbumMetadata(id=aid))

        result = refresh_browsable(gallery)

        assert result.errors == (
            BrowsableRefreshError(
                BrowsableRefreshErrorKind.DUPLICATE_ALBUM_ID,
                album_dir,
                album_id=aid,
                albums=(album_dir, copy),
            ),
        )
        # The previous render survives.
        assert (gallery / BROWSABLE_DIR / "public" / "timeline").is_dir()


class TestBrowsableRefreshDuplicateCollectionIds:
    def test_collections_sharing_an_id_abort_before_removing_anything(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: only the last collection was rendered, and the refresh passed."""
        gallery = make_gallery(tmp_path)
        _, aid = _setup_album(gallery, "2024-07-14 - Trip")
        col_dir, cid = make_event(gallery, "2024 - Summer", albums=[aid])
        assert refresh_browsable(gallery).success
        copy, _ = make_event(gallery, "2024 - Summer copy")
        save_collection_metadata(
            copy,
            CollectionMetadata(
                id=cid,
            ),
        )

        result = refresh_browsable(gallery)

        assert result.errors == (
            BrowsableRefreshError(
                BrowsableRefreshErrorKind.DUPLICATE_COLLECTION_ID,
                col_dir,
                collection_id=cid,
                collections=(col_dir, copy),
            ),
        )
        # The previous render survives.
        assert (gallery / BROWSABLE_DIR / "public" / "timeline").is_dir()


class TestBrowsableRefreshFilesystemErrors:
    @pytest.mark.skipif(
        os.geteuid() == 0,
        reason="root writes whatever the permissions",
    )
    def test_failed_write_is_an_error(self, tmp_path: Path) -> None:
        """Regression: the OSError left as a traceback, browsable/ half-built."""
        gallery = make_gallery(tmp_path)
        _setup_album(gallery, "2024-07-14 - Trip")
        gallery.chmod(0o500)
        try:
            result = refresh_browsable(gallery)
        finally:
            gallery.chmod(0o700)

        assert result.errors == (
            BrowsableRefreshError(
                BrowsableRefreshErrorKind.FILESYSTEM_ERROR,
                gallery / BROWSABLE_DIR,
                cause=result.errors[0].cause,
            ),
        )
        assert isinstance(result.errors[0].cause, PermissionError)
        assert result.symlinks_created == 0

    @pytest.mark.skipif(
        os.geteuid() == 0,
        reason="root writes whatever the permissions",
    )
    def test_failed_write_leaves_the_previous_tree(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _setup_album(gallery, "2024-07-14 - Trip")
        assert refresh_browsable(gallery).success
        before = sorted((gallery / BROWSABLE_DIR).rglob("*"))
        _setup_album(gallery, "2024-07-15 - Lake")
        gallery.chmod(0o500)
        try:
            result = refresh_browsable(gallery)
        finally:
            gallery.chmod(0o700)

        assert not result.success
        after = sorted((gallery / BROWSABLE_DIR).rglob("*"))
        assert after == before
        assert all(p.exists() for p in after)


class TestBrowsableRefreshLinkCollisions:
    def test_album_listed_twice_in_an_event_renders_once(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _, aid = _setup_album(gallery, "2024-07-14 - Trip")
        make_event(gallery, "2024-07 - Summer", albums=[aid, aid])

        result = refresh_browsable(gallery)

        assert result.success
        album_links = (
            gallery
            / BROWSABLE_DIR
            / "public"
            / "timeline"
            / "2024"
            / "2024-07 - Summer"
            / "2024-07-14 - Trip"
        )
        assert sorted(p.name for p in album_links.iterdir()) == [
            "main-jpg",
            "main-vid",
        ]

    def test_two_targets_for_one_link_abort_before_removing_anything(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _setup_album(gallery, "2024-07-14 - Trip")
        assert refresh_browsable(gallery).success
        twin = gallery / "albums" / "elsewhere" / "2024-07-14 - Trip"
        write_file(twin / "ios-main" / "orig-img" / "IMG_0002.HEIC")
        (twin / "main-jpg").mkdir(parents=True)
        save_album_metadata(twin, AlbumMetadata(id=generate_album_id()))

        result = refresh_browsable(gallery)

        link = (
            gallery
            / BROWSABLE_DIR
            / "public"
            / "timeline"
            / "2024"
            / "2024-07-14 - Trip"
            / "main-jpg"
        )
        assert result.errors == (
            BrowsableRefreshError(
                BrowsableRefreshErrorKind.LINK_COLLISION,
                link,
                targets=(
                    gallery / "albums" / "2024" / "2024-07-14 - Trip" / "main-jpg",
                    twin / "main-jpg",
                ),
            ),
        )
        # The previous render survives.
        assert (link.parent / "main-vid").is_symlink()
