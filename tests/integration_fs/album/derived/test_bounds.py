"""Where an album was, from its files or from what the user wrote."""

from pathlib import Path

import pytest

from photree.album.derived.bounds import (
    bounds_path,
    compute_bounds,
    load_album_boxes,
    refresh_bounds,
)
from photree.album.derived.exif_cache.protocol import (
    EXIF_CACHE_VERSION,
    ExifCache,
    ExifCacheEntry,
)
from photree.album.derived.exif_cache.store import save_exif_cache
from photree.album.store.curated import find_curated_problems, location_path
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE
from photree.common.exif import GpsPosition
from photree.common.geo import Box
from tests.testkit import make_album, write_file


def _positions(*points: tuple[float, float]) -> list[GpsPosition]:
    return [GpsPosition(latitude=lat, longitude=lon) for lat, lon in points]


def _box(*points: tuple[float, float]) -> Box | None:
    return compute_bounds(_positions(*points)).as_box()


@pytest.fixture
def album(tmp_path: Path) -> Path:
    album, _ = make_album(tmp_path, "2024-07-14 - Lake")
    return album


def _cache(album: Path, *points: tuple[float, float]) -> None:
    save_exif_cache(
        album,
        DEFAULT_MEDIA_SOURCE,
        ExifCache(
            version=EXIF_CACHE_VERSION,
            files={
                f"main-jpg/{n}": ExifCacheEntry(
                    mtime=1,
                    file_name=f"main-jpg/{n}.jpg",
                    timestamp=None,
                    latitude=latitude,
                    longitude=longitude,
                )
                for n, (latitude, longitude) in enumerate(points)
            },
        ),
    )


class TestComputeBounds:
    def test_none_without_a_position(self) -> None:
        assert _box() is None

    def test_box_is_around_the_positions(self) -> None:
        assert _box((38.7, -9.1), (38.8, -9.4)) == Box(38.7, -9.4, 38.8, -9.1)

    def test_few_positions_elsewhere_do_not_widen_it(self) -> None:
        near = [(38.7 + n / 1000, -9.1) for n in range(19)]

        assert _box(*near, (51.5, -0.1)) == Box(38.701, -9.1, 38.718, -9.1)

    def test_box_may_cross_the_180th_meridian(self) -> None:
        assert _box((-17, 179.5), (-16, -179.5)) == Box(-17, 179.5, -16, -179.5)


class TestRefresh:
    def test_saves_the_box_and_follows_the_exif(self, album: Path) -> None:
        _cache(album, (38.7, -9.1))
        refresh_bounds(album, exif_changed=False)
        assert load_album_boxes(album) == (Box(38.7, -9.1, 38.7, -9.1),)

        _cache(album, (40.7, -8.1))
        refresh_bounds(album, exif_changed=False)
        assert load_album_boxes(album) == (Box(38.7, -9.1, 38.7, -9.1),)
        refresh_bounds(album, exif_changed=True)
        assert load_album_boxes(album) == (Box(40.7, -8.1, 40.7, -8.1),)

    def test_rebuilds_one_it_cannot_read(self, album: Path) -> None:
        _cache(album)
        write_file(bounds_path(album), "south: [")
        assert load_album_boxes(album) == ()

        refresh_bounds(album, exif_changed=False)

        assert "south: null" in bounds_path(album).read_text(encoding="utf-8")


class TestCuratedPlaces:
    def test_what_the_user_wrote_comes_first(self, album: Path) -> None:
        _cache(album, (38.7, -9.1))
        refresh_bounds(album, exif_changed=True)
        write_file(
            location_path(album),
            (
                "areas:\n"
                "- {place: Sintra, south: 38.7, west: -9.5, north: 38.9, east: -9.3}\n"
                "- {place: Porto, south: 41, west: -9, north: 42, east: -8}\n"
            ),
        )

        assert load_album_boxes(album) == (
            Box(38.7, -9.5, 38.9, -9.3),
            Box(41, -9, 42, -8),
        )
        assert find_curated_problems(album) == ()

    @pytest.mark.parametrize("text", ["note: x\n", "areas: []\n"])
    def test_a_file_without_places_leaves_that_of_the_files(
        self,
        album: Path,
        text: str,
    ) -> None:
        _cache(album, (38.7, -9.1))
        refresh_bounds(album, exif_changed=True)
        write_file(location_path(album), text)

        assert load_album_boxes(album) == (Box(38.7, -9.1, 38.7, -9.1),)

    def test_a_place_that_is_no_box_is_a_problem(self, album: Path) -> None:
        write_file(location_path(album), "areas:\n- {place: Sintra, south: 38.7}\n")

        [problem] = find_curated_problems(album)

        assert problem.path == location_path(album)
