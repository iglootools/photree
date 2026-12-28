from pathlib import Path

from photree.album.check.media_metadata import (
    MediaType,
    UnmatchedKey,
    check_media_metadata,
)
from photree.album.id import generate_album_id, generate_media_id
from photree.album.refresh import refresh_media_metadata
from photree.album.store.media_metadata import (
    MediaMetadata,
    MediaSourceMediaMetadata,
    load_media_metadata,
    save_media_metadata,
)
from photree.album.store.media_source import (
    DEFAULT_MEDIA_SOURCE,
    MediaKey,
    MediaSourceName,
)
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.metadata import save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.foundation.ids import MediaId
from tests.testkit import write_file


def _setup_ios_album(album_dir: Path) -> None:
    album_dir.mkdir(parents=True, exist_ok=True)
    save_album_metadata(album_dir, AlbumMetadata(id=generate_album_id()))
    write_file(album_dir / "ios-main" / "orig-img" / "IMG_0410.HEIC")
    write_file(album_dir / "ios-main" / "orig-img" / "IMG_0411.HEIC")
    write_file(album_dir / "ios-main" / "orig-vid" / "IMG_0115.MOV")
    (album_dir / "main-img").mkdir(parents=True, exist_ok=True)
    (album_dir / "main-jpg").mkdir(parents=True, exist_ok=True)


class TestMediaMetadataCheckInSync:
    def test_in_sync_after_refresh(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_ios_album(album)
        refresh_media_metadata(album)

        result = check_media_metadata(
            album,
            media_sources=discover_media_sources(album),
        )

        assert result.has_media_metadata
        assert result.in_sync
        assert result.image_count == 2
        assert result.video_count == 1
        assert not result.new_keys
        assert not result.stale_keys
        assert not result.duplicate_ids


class TestMediaMetadataCheckMissing:
    def test_missing_media_yaml(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_ios_album(album)

        result = check_media_metadata(
            album,
            media_sources=discover_media_sources(album),
        )

        assert not result.has_media_metadata
        assert not result.in_sync


class TestMediaMetadataCheckNewFiles:
    def test_new_files_detected(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_ios_album(album)
        refresh_media_metadata(album)

        write_file(album / "ios-main" / "orig-img" / "IMG_0412.HEIC")

        result = check_media_metadata(
            album,
            media_sources=discover_media_sources(album),
        )

        assert not result.in_sync
        assert len(result.new_keys) == 1
        assert result.new_keys[0] == UnmatchedKey(
            DEFAULT_MEDIA_SOURCE,
            MediaType.IMAGE,
            MediaKey("0412"),
        )

    def test_new_video_detected(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_ios_album(album)
        refresh_media_metadata(album)

        write_file(album / "ios-main" / "orig-vid" / "IMG_0200.MOV")

        result = check_media_metadata(
            album,
            media_sources=discover_media_sources(album),
        )

        assert not result.in_sync
        assert len(result.new_keys) == 1
        assert result.new_keys[0] == UnmatchedKey(
            DEFAULT_MEDIA_SOURCE,
            MediaType.VIDEO,
            MediaKey("0200"),
        )


class TestMediaMetadataCheckStaleFiles:
    def test_removed_files_detected(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_ios_album(album)
        refresh_media_metadata(album)

        (album / "ios-main" / "orig-img" / "IMG_0410.HEIC").unlink()

        result = check_media_metadata(
            album,
            media_sources=discover_media_sources(album),
        )

        assert not result.in_sync
        assert len(result.stale_keys) == 1
        assert result.stale_keys[0] == UnmatchedKey(
            DEFAULT_MEDIA_SOURCE,
            MediaType.IMAGE,
            MediaKey("0410"),
        )


class TestMediaMetadataCheckDuplicateIds:
    def test_duplicate_uuids_detected(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_ios_album(album)

        # Manually create media.yaml with a duplicate UUID
        dup_id = generate_media_id()
        save_media_metadata(
            album,
            MediaMetadata(
                media_sources={
                    DEFAULT_MEDIA_SOURCE: MediaSourceMediaMetadata(
                        images={dup_id: "0410"},
                        videos={dup_id: "0115"},
                    ),
                },
            ),
        )

        result = check_media_metadata(
            album,
            media_sources=discover_media_sources(album),
        )

        assert not result.in_sync
        assert len(result.duplicate_ids) == 1
        assert result.duplicate_ids[0].uuid == dup_id
        assert result.duplicate_ids[0].count == 2


class TestMediaMetadataCheckInvalidIds:
    def test_id_that_is_not_a_uuid_is_invalid_but_in_sync(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_ios_album(album)
        save_media_metadata(
            album,
            MediaMetadata(
                media_sources={
                    DEFAULT_MEDIA_SOURCE: MediaSourceMediaMetadata(
                        images={
                            MediaId("not-a-uuid"): MediaKey("0410"),
                            generate_media_id(): MediaKey("0411"),
                        },
                        videos={generate_media_id(): MediaKey("0115")},
                    ),
                },
            ),
        )

        result = check_media_metadata(
            album,
            media_sources=discover_media_sources(album),
        )

        assert result.invalid_ids == ("not-a-uuid",)
        assert result.in_sync


class TestMediaMetadataCheckStaleMediaSource:
    def test_stale_media_source_detected(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_ios_album(album)
        refresh_media_metadata(album)

        # Add entries for a media source that no longer exists
        meta = MediaMetadata(
            media_sources={
                DEFAULT_MEDIA_SOURCE: MediaSourceMediaMetadata(
                    images={generate_media_id(): "0410", generate_media_id(): "0411"},
                    videos={generate_media_id(): "0115"},
                ),
                MediaSourceName("deleted"): MediaSourceMediaMetadata(
                    images={generate_media_id(): "9999"},
                    videos={},
                ),
            },
        )
        save_media_metadata(album, meta)

        result = check_media_metadata(
            album,
            media_sources=discover_media_sources(album),
        )

        assert not result.in_sync
        stale_sources = {k.media_source for k in result.stale_keys}
        assert "deleted" in stale_sources

    def test_refresh_gives_the_later_duplicate_a_new_id(self, tmp_path: Path) -> None:
        album = tmp_path / "album"
        _setup_ios_album(album)
        save_media_metadata(
            album,
            MediaMetadata(
                media_sources={
                    DEFAULT_MEDIA_SOURCE: MediaSourceMediaMetadata(
                        images={MediaId("dup"): "0410", MediaId("own"): "0411"},
                        videos={MediaId("dup"): "0115"},
                    ),
                },
            ),
        )

        result = refresh_media_metadata(album, new_id=lambda: MediaId("fresh"))

        meta = load_media_metadata(album)
        assert meta is not None
        assert meta.media_sources[DEFAULT_MEDIA_SOURCE].images == {
            "dup": "0410",
            "own": "0411",
        }
        assert meta.media_sources[DEFAULT_MEDIA_SOURCE].videos == {"fresh": "0115"}
        assert dict(result.by_media_source)[DEFAULT_MEDIA_SOURCE].reassigned == 1
        assert check_media_metadata(album, discover_media_sources(album)).in_sync

    def test_refresh_reassigns_an_id_shared_across_media_sources(
        self,
        tmp_path: Path,
    ) -> None:
        album = tmp_path / "album"
        _setup_ios_album(album)
        write_file(album / "std-nelu" / "orig-img" / "sunset.jpg")
        save_media_metadata(
            album,
            MediaMetadata(
                media_sources={
                    DEFAULT_MEDIA_SOURCE: MediaSourceMediaMetadata(
                        images={MediaId("dup"): "0410", MediaId("own"): "0411"},
                        videos={MediaId("vid"): "0115"},
                    ),
                    MediaSourceName("nelu"): MediaSourceMediaMetadata(
                        images={MediaId("dup"): "sunset"},
                    ),
                },
            ),
        )

        refresh_media_metadata(album, new_id=lambda: MediaId("fresh"))

        meta = load_media_metadata(album)
        assert meta is not None
        assert meta.media_sources[DEFAULT_MEDIA_SOURCE].images[MediaId("dup")] == "0410"
        assert meta.media_sources[MediaSourceName("nelu")].images == {"fresh": "sunset"}
        assert check_media_metadata(album, discover_media_sources(album)).in_sync
