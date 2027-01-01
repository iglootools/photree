"""The regions of a gallery, and the themes that look for them."""

import csv
import io
import json
from pathlib import Path

import pytest

from photree.album.store.curated import location_path
from photree.collection.check import (
    CollectionIssueCode,
    build_gallery_lookup,
    check_all_collections,
)
from photree.collection.refresh import refresh_collections
from photree.collection.refresh.result import CollectionRefreshErrorKind
from photree.collection.store.metadata import (
    load_collection_metadata,
)
from photree.collection.store.protocol import ThemeFilter
from photree.collection.themes.query.conditions import is_in_regions
from photree.collection.themes.regions import (
    compute_region_shares,
    load_regions,
    regions_path,
)
from photree.common.geo import Box
from photree.foundation.ids import RegionId
from photree.foundation.metadata_io import InvalidMetadataError
from tests.fakes import invoke_cli
from tests.testkit import make_gallery, make_gallery_album, make_theme, write_file

_SINTRA = [[-9.6, 38.7], [-9.3, 38.7], [-9.3, 38.9], [-9.6, 38.9], [-9.6, 38.7]]
_PORTO = [[-8.8, 41.0], [-8.4, 41.0], [-8.4, 41.3], [-8.8, 41.3], [-8.8, 41.0]]


def _feature(region_id: object, *ring: object, title: str = "Title") -> object:
    return {
        "type": "Feature",
        "properties": {"id": region_id, "title": title, "note": "kept"},
        "geometry": {"type": "Polygon", "coordinates": list(ring)},
    }


def _write_regions(gallery: Path, *features: object) -> None:
    write_file(
        regions_path(gallery),
        json.dumps({"type": "FeatureCollection", "features": features}),
    )


def _set(theme: Path, *args: str) -> tuple[int, str]:
    result = invoke_cli(["collection", "metadata", "set", "-c", str(theme), *args])
    return result.exit_code, result.output


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    gallery = make_gallery(tmp_path, faces_enabled=False)
    _write_regions(
        gallery,
        _feature("sintra", _SINTRA, title="Sintra hills"),
        {
            "type": "Feature",
            "properties": {"id": "north", "title": "North"},
            "geometry": {"type": "MultiPolygon", "coordinates": [[_PORTO]]},
        },
    )
    return gallery


@pytest.fixture
def lake(gallery: Path) -> str:
    """Return the ID of an album in Sintra; there is another one elsewhere."""
    album, album_id = make_gallery_album(gallery, "2024-07-14 - Lake")
    write_file(
        location_path(album),
        "areas:\n- {south: 38.75, west: -9.5, north: 38.8, east: -9.4}\n",
    )
    make_gallery_album(gallery, "2024-07-15 - Home")
    return album_id


class TestLoad:
    def test_reads_polygons_and_multipolygons(self, gallery: Path) -> None:
        regions = load_regions(gallery)

        assert [(r.id, r.title) for r in regions.values()] == [
            ("sintra", "Sintra hills"),
            ("north", "North"),
        ]
        assert regions[RegionId("north")].polygons == ((tuple(map(tuple, _PORTO)),),)

    def test_a_gallery_may_have_none(self, tmp_path: Path) -> None:
        assert load_regions(make_gallery(tmp_path)) == {}

    @pytest.mark.parametrize(
        "features",
        [
            [_feature("a", _SINTRA), _feature("a", _PORTO)],
            [_feature("", _SINTRA)],
            [_feature("a")],
            [_feature("a", _SINTRA[:2])],
            [
                {
                    "type": "Feature",
                    "properties": {"id": "a", "title": "A"},
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                },
            ],
        ],
        ids=["same-id", "empty-id", "no-ring", "two-points", "point"],
    )
    def test_refuses_what_is_no_region(
        self,
        gallery: Path,
        features: list[object],
    ) -> None:
        _write_regions(gallery, *features)

        with pytest.raises(InvalidMetadataError):
            load_regions(gallery)

    def test_refuses_what_is_not_json(self, gallery: Path) -> None:
        write_file(regions_path(gallery), "{")

        with pytest.raises(InvalidMetadataError):
            load_regions(gallery)


class TestShares:
    @pytest.mark.parametrize(
        ("elsewhere", "expected"),
        [(1, True), (2, False)],
        ids=["half", "third"],
    )
    def test_half_of_an_album_is_enough(
        self,
        gallery: Path,
        elsewhere: int,
        *,
        expected: bool,
    ) -> None:
        # The share of the first box is worked out as slightly less than 1.
        boxes = [Box(38.77, -9.475, 38.79, -9.455), *[Box(37, -8, 38, -7)] * elsewhere]

        shares = compute_region_shares(boxes, load_regions(gallery).values())

        assert is_in_regions(shares, [RegionId("sintra")]) is expected


class TestThemes:
    def test_theme_lists_the_albums_of_its_region(
        self,
        gallery: Path,
        lake: str,
    ) -> None:
        theme = make_theme(gallery, "Sintra")

        code, output = _set(
            theme,
            *("--region", "sintra", "--remove-activity", "knitting"),
        )

        assert code == 0, output
        assert "regions: (none) -> sintra" in output
        metadata = load_collection_metadata(theme)
        assert metadata is not None
        assert metadata.filter == ThemeFilter(regions=["sintra"])
        assert metadata.matched is not None
        assert metadata.matched.albums == [lake]
        assert "regions: sintra" in (
            invoke_cli(["collection", "show", "-c", str(theme)]).output
        )

    def test_changes_one_region_at_a_time(self, gallery: Path) -> None:
        theme = make_theme(gallery, "Portugal")
        _set(theme, "--region", "sintra")

        code, output = _set(theme, "--add-region", "north", "--remove-region", "sintra")

        assert code == 0, output
        assert "regions: sintra -> north" in output

    def test_needs_a_second_activity(self, gallery: Path) -> None:
        theme = make_theme(gallery, "Sintra")

        code, output = _set(
            theme,
            *("--region", "sintra", "--remove-activity", "knitting"),
            *("--and-activity", "meal"),
        )
        assert code == 2
        assert "--and-activity needs an activity" in output
        code, output = _set(theme, "--activity", "hiking", "--and-activity", "meal")

        assert code == 0, output
        assert "and activities: (none) -> meal" in output
        assert "and activities: meal" in (
            invoke_cli(["collection", "show", "-c", str(theme)]).output
        )
        code, output = _set(theme, "--remove-and-activity", "meal")
        assert "and activities: meal -> (none)" in output

    def test_excludes_an_activity(self, gallery: Path) -> None:
        theme = make_theme(gallery, "Sintra")

        code, output = _set(
            theme,
            *("--remove-activity", "knitting", "--exclude-activity", "meal"),
        )
        assert code == 2
        assert "--exclude-activity" in output
        code, output = _set(theme, "--region", "sintra", "--exclude-activity", "meal")

        assert code == 0, output
        assert "excluded activities: (none) -> meal" in output
        assert "excluded activities: meal" in (
            invoke_cli(["collection", "show", "-c", str(theme)]).output
        )
        code, output = _set(theme, "--unexclude-activity", "meal")
        assert "excluded activities: meal -> (none)" in output

    def test_sets_how_many_people(self, gallery: Path) -> None:
        theme = make_theme(gallery, "Sintra")

        code, output = _set(theme, "--people-at-least", "10")

        assert code == 0, output
        assert "people at least: (any) -> 10" in output
        assert "people at least: 10" in (
            invoke_cli(["collection", "show", "-c", str(theme)]).output
        )
        code, output = _set(theme, "--people-at-least", "0")
        assert "people at least: 10 -> (any)" in output

    def test_a_region_the_gallery_lacks_is_refused(self, gallery: Path) -> None:
        theme = make_theme(gallery, "Sintra")

        code, output = _set(theme, "--region", "sintar")

        assert code == 2
        assert "It has: sintra, north." in output

    def test_a_region_gone_or_unreadable_stops_the_refresh(self, gallery: Path) -> None:
        theme = make_theme(gallery, "Sintra")
        _set(theme, "--region", "sintra")
        before = load_collection_metadata(theme)

        _write_regions(gallery)
        [error] = refresh_collections(gallery).errors
        assert error.kind is CollectionRefreshErrorKind.UNKNOWN_REGION
        assert (error.path, error.name) == (theme, "sintra")
        assert self._issues(gallery) == [CollectionIssueCode.UNKNOWN_REGION]

        write_file(regions_path(gallery), "{")
        [error] = refresh_collections(gallery).errors
        assert error.kind is CollectionRefreshErrorKind.UNREADABLE_REGIONS
        assert self._issues(gallery) == [CollectionIssueCode.INVALID_METADATA]
        assert load_collection_metadata(theme) == before

    def _issues(self, gallery: Path) -> list[CollectionIssueCode]:
        results = check_all_collections(gallery, build_gallery_lookup(gallery))
        return [issue.code for r in results for issue in r.issues]


class TestListRegions:
    def test_counts_the_albums(self, gallery: Path, lake: str) -> None:
        assert lake
        args = ["gallery", "list-regions", "-g", str(gallery)]

        rows = csv.reader(io.StringIO(invoke_cli([*args, "-o", "csv"]).stdout))

        assert list(rows) == [
            ["id", "title", "albums"],
            ["sintra", "Sintra hills", "1"],
            ["north", "North", "0"],
        ]
        assert "sintra  Sintra hills  (1 album(s))" in invoke_cli(args).output

    def test_says_where_to_write_them(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)

        output = invoke_cli(["gallery", "list-regions", "-g", str(gallery)]).output

        assert "No regions." in output
        assert "regions.geojson" in output.replace("\n", "")
