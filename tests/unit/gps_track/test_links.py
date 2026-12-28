from pathlib import Path

import pytest

from photree.foundation.activity import Activity
from photree.foundation.ids import ExternalId
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import write_yaml
from photree.gps_track.links import (
    check_gps_links,
    find_album_activities,
    parse_gps_links,
)

_KNOWN = ExternalId("gps-track_known")


def _album(parent: Path, name: str, activities: object) -> Path:
    curated = parent / name / PHOTREE_DIR / "curated"
    curated.mkdir(parents=True)
    write_yaml(curated / "activities.yaml", activities)
    return parent / name


class TestParseGpsLinks:
    def test_reads_only_the_links(self) -> None:
        recorded = [{"gps-track": _KNOWN, "device": "x"}, {"device": "y"}, "text"]

        assert parse_gps_links({"recorded": recorded}) == (_KNOWN,)

    def test_any_other_shape_has_none(self) -> None:
        assert parse_gps_links({"activities": [{"type": "hiking"}]}) == ()
        assert parse_gps_links({"recorded": "text"}) == ()


class TestFindAlbumActivities:
    @pytest.mark.parametrize(
        ("entry", "expected"),
        [
            ({}, {"meal", "cycling", "hiking"}),
            ({"activities": ["hiking"]}, {"meal", "hiking"}),
            ({"activities": []}, {"meal"}),
        ],
        ids=["of-the-track", "of-the-entry", "none-counts"],
    )
    def test_adds_those_of_its_tracks(
        self,
        entry: dict[str, object],
        expected: set[str],
    ) -> None:
        raw: dict[str, object] = {
            "activities": [{"type": "meal"}],
            "recorded": [{"gps-track": _KNOWN, **entry}, {"gps-track": "gone"}],
        }

        found = find_album_activities(
            raw,
            {_KNOWN: (Activity("cycling"), Activity("hiking"))},
        )

        assert found == expected


class TestCheckGpsLinks:
    def test_reports_broken_links_and_unusable_files(self, tmp_path: Path) -> None:
        good = _album(tmp_path, "good", {"recorded": [{"gps-track": _KNOWN}]})
        broken = _album(tmp_path, "broken", {"recorded": [{"gps-track": "gone"}]})
        unusable = _album(tmp_path, "unusable", ["a list"])
        without = tmp_path / "without"
        without.mkdir()

        issues = check_gps_links([good, broken, unusable, without], {_KNOWN})

        assert [(i.path.relative_to(tmp_path).parts[0], i.link) for i in issues] == [
            ("broken", "gone"),
            ("unusable", ""),
        ]
        assert issues[1].error is not None
