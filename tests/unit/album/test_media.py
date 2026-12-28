from photree.album.media import compute_media_id_transfer
from photree.album.store.media_metadata import MediaMetadata, MediaSourceMediaMetadata
from photree.album.store.media_source import (
    DEFAULT_MEDIA_SOURCE,
    MediaKey,
    MediaSourceName,
)
from photree.foundation.ids import MediaId

_IMAGE = False
_VIDEO = True


def _ids(
    images: dict[MediaId, str] | None = None,
    videos: dict[MediaId, str] | None = None,
) -> MediaSourceMediaMetadata:
    return MediaSourceMediaMetadata(images=images or {}, videos=videos or {})


class TestComputeMediaIdTransfer:
    def test_moved_image_id_leaves_source_and_joins_dest(self) -> None:
        source = MediaMetadata(
            media_sources={
                DEFAULT_MEDIA_SOURCE: _ids(
                    images={MediaId("u1"): "0001", MediaId("u2"): "0002"},
                ),
            },
        )
        dest = MediaMetadata(
            media_sources={DEFAULT_MEDIA_SOURCE: _ids(images={MediaId("u3"): "0003"})},
        )

        source_after, dest_after = compute_media_id_transfer(
            source,
            dest,
            {(DEFAULT_MEDIA_SOURCE, _IMAGE): frozenset({MediaKey("0001")})},
        )

        assert source_after.media_sources[DEFAULT_MEDIA_SOURCE].images == {"u2": "0002"}
        assert dest_after.media_sources[DEFAULT_MEDIA_SOURCE].images == {
            "u3": "0003",
            "u1": "0001",
        }

    def test_image_and_video_with_one_key_move_separately(self) -> None:
        source = MediaMetadata(
            media_sources={
                DEFAULT_MEDIA_SOURCE: _ids(
                    images={MediaId("img"): "0001"},
                    videos={MediaId("vid"): "0001"},
                ),
            },
        )

        source_after, dest_after = compute_media_id_transfer(
            source,
            MediaMetadata(),
            {(DEFAULT_MEDIA_SOURCE, _VIDEO): frozenset({MediaKey("0001")})},
        )

        assert source_after.media_sources[DEFAULT_MEDIA_SOURCE] == _ids(
            images={MediaId("img"): "0001"},
        )
        assert dest_after.media_sources[DEFAULT_MEDIA_SOURCE] == _ids(
            videos={MediaId("vid"): "0001"},
        )

    def test_stale_dest_entry_for_moved_key_is_replaced(self) -> None:
        source = MediaMetadata(
            media_sources={DEFAULT_MEDIA_SOURCE: _ids(images={MediaId("u1"): "0001"})},
        )
        dest = MediaMetadata(
            media_sources={
                DEFAULT_MEDIA_SOURCE: _ids(images={MediaId("stale"): "0001"}),
            },
        )

        _, dest_after = compute_media_id_transfer(
            source,
            dest,
            {(DEFAULT_MEDIA_SOURCE, _IMAGE): frozenset({MediaKey("0001")})},
        )

        assert dest_after.media_sources[DEFAULT_MEDIA_SOURCE].images == {"u1": "0001"}

    def test_dest_is_unchanged_when_source_has_no_ids(self) -> None:
        dest = MediaMetadata(
            media_sources={
                MediaSourceName("other"): _ids(images={MediaId("u9"): "0009"}),
            },
        )

        source_after, dest_after = compute_media_id_transfer(
            MediaMetadata(),
            dest,
            {(DEFAULT_MEDIA_SOURCE, _IMAGE): frozenset({MediaKey("0001")})},
        )

        assert source_after == MediaMetadata()
        assert dest_after == dest

    def test_other_media_sources_are_untouched(self) -> None:
        source = MediaMetadata(
            media_sources={
                DEFAULT_MEDIA_SOURCE: _ids(images={MediaId("u1"): "0001"}),
                MediaSourceName("bruno"): _ids(images={MediaId("u2"): "0001"}),
            },
        )

        source_after, dest_after = compute_media_id_transfer(
            source,
            MediaMetadata(),
            {(DEFAULT_MEDIA_SOURCE, _IMAGE): frozenset({MediaKey("0001")})},
        )

        assert source_after.media_sources[MediaSourceName("bruno")] == _ids(
            images={MediaId("u2"): "0001"},
        )
        assert "bruno" not in dest_after.media_sources
