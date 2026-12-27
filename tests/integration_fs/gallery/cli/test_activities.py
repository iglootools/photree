"""``list-activities``, and ``rename-activity`` that makes it shorter."""

import csv
from io import StringIO
from pathlib import Path

import pytest

from photree.album.curating import load_curated_state
from photree.album.store.curated import activities_path
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import CollectionMetadata
from photree.gps_track.store.metadata import (
    load_gps_track_metadata,
    save_gps_track_metadata,
)
from tests.fakes import invoke_cli
from tests.testkit import (
    make_event,
    make_gallery,
    make_gallery_album,
    make_gps_track,
    make_theme,
    tree_snapshot,
)


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path, faces_enabled=False)


def _list(gallery: Path, *flags: str) -> str:
    result = invoke_cli(["gallery", "list-activities", "-g", str(gallery), *flags])
    assert result.exit_code == 0, result.output
    return result.stdout


def _rename(gallery: Path, old: str, new: str, *flags: str) -> tuple[int, str]:
    result = invoke_cli(
        ["gallery", "rename-activity", old, new, "-g", str(gallery), *flags],
    )
    return result.exit_code, result.output


def _collection(directory: Path) -> CollectionMetadata:
    metadata = load_collection_metadata(directory)
    assert metadata is not None
    return metadata


def _set_event_activities(event: Path, activities: list[str]) -> None:
    save_collection_metadata(
        event,
        _collection(event).model_copy(update={"activities": activities}),
    )


class TestListActivities:
    def test_counts_what_has_each_and_names_the_themes(self, gallery: Path) -> None:
        make_gallery_album(gallery, "2024-07-14 - Lake", activities=["hiking", "meal"])
        make_gallery_album(gallery, "2024-07-15 - Peak", activities=["hiking"])
        event, _ = make_event(gallery, "2024-07 - Iceland")
        _set_event_activities(event, ["trip"])
        make_gps_track(gallery)
        make_theme(gallery, "Hikes", activities=["hiking", "hikking"])

        assert (
            "hiking  (2 album(s), 1 GPS track(s))  themes: Hikes\n"
            "hikking  (unused)  themes: Hikes\n"
            "meal  (1 album(s))\n"
            "trip  (1 event(s))\n"
        ) in _list(gallery)

    def test_csv(self, gallery: Path) -> None:
        make_gallery_album(gallery, "2024-07-14 - Lake", activities=["hiking"])
        make_theme(gallery, "Hikes", activities=["hiking"])
        make_theme(gallery, "Outdoors", activities=["hiking"])

        [row] = csv.DictReader(StringIO(_list(gallery, "--output", "csv")))

        assert row == {
            "activity": "hiking",
            "albums": "1",
            "events": "0",
            "gps_tracks": "0",
            "themes": "Hikes; Outdoors",
        }

    def test_none(self, gallery: Path) -> None:
        assert _list(gallery) == "No activities.\n"


class TestRenameActivity:
    def test_changes_it_everywhere_and_refreshes(self, gallery: Path) -> None:
        album, album_id = make_gallery_album(gallery, "2024-07-14 - Lake")
        path = activities_path(album)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "# Mine\nactivities:\n- type: hike  # short\n  basis: photos\n",
            encoding="utf-8",
        )
        event, event_id = make_event(gallery, "2024-07-14 - Outing", albums=[album_id])
        _set_event_activities(event, ["hike", "trip"])
        theme = make_theme(gallery, "Hikes", activities=["hike"])
        track, metadata = make_gps_track(gallery)
        save_gps_track_metadata(
            track,
            metadata.model_copy(update={"activities": ("hike",)}),
        )

        code, output = _rename(gallery, "hike", "trek")

        assert code == 0, output
        assert "in 1 album(s), 2 collection(s) and 1 GPS track(s)" in output
        assert path.read_text(encoding="utf-8") == (
            '# Mine\nactivities:\n- type: "trek"  # short\n  basis: photos\n'
        )
        assert _collection(event).activities == ["trek", "trip"]
        wanted, matched = _collection(theme).filter, _collection(theme).matched
        assert wanted is not None
        assert wanted.activities == ["trek"]
        assert matched is not None
        assert matched.collections == [event_id]
        [track_dir] = (gallery / "gps-tracks" / "2024").iterdir()
        after = load_gps_track_metadata(track_dir)
        assert after is not None
        assert after.activities == ("trek",)

    def test_merges_into_an_activity_that_is_there(self, gallery: Path) -> None:
        album, _ = make_gallery_album(
            gallery,
            "2024-07-14 - Lake",
            activities=["hike", "hiking"],
        )
        theme = make_theme(gallery, "Hikes", activities=["hiking", "hike"])

        code, output = _rename(gallery, "hike", "hiking")

        assert code == 0, output
        assert load_curated_state(album).activities == ("hiking",)
        wanted = _collection(theme).filter
        assert wanted is not None
        assert wanted.activities == ["hiking"]

    def test_dry_run_changes_nothing(self, gallery: Path) -> None:
        make_gallery_album(gallery, "2024-07-14 - Lake", activities=["hike"])
        before = tree_snapshot(gallery)

        code, output = _rename(gallery, "hike", "hiking", "--dry-run")

        assert code == 0, output
        assert "Would rename hike to hiking in 1 album(s)" in output
        assert tree_snapshot(gallery) == before

    def test_refuses_what_a_recording_says(self, gallery: Path) -> None:
        make_gallery_album(gallery, "2024-07-14 - Lake", activities=["hiking"])
        track, _ = make_gps_track(gallery)
        before = tree_snapshot(gallery)

        code, output = _rename(gallery, "hiking", "trek")

        assert code == 1
        assert track.name in output
        assert tree_snapshot(gallery) == before

    def test_renames_a_second_activity_of_a_theme(self, gallery: Path) -> None:
        theme = make_theme(gallery, "Shared meals", activities=["meal"])
        metadata = _collection(theme)
        assert metadata.filter is not None
        wanted = metadata.filter.model_copy(update={"and_activities": ["freinds"]})
        save_collection_metadata(theme, metadata.model_copy(update={"filter": wanted}))

        code, output = _rename(gallery, "freinds", "friends")

        assert code == 0, output
        renamed = _collection(theme).filter
        assert renamed is not None
        assert renamed.and_activities == ["friends"]

    def test_refuses_a_theme_that_would_exclude_what_it_wants(
        self,
        gallery: Path,
    ) -> None:
        theme = make_theme(gallery, "Day hikes", activities=["hiking"])
        metadata = _collection(theme)
        assert metadata.filter is not None
        excluding = metadata.filter.model_copy(
            update={"excluded_activities": ["backpacking"]},
        )
        save_collection_metadata(
            theme,
            metadata.model_copy(update={"filter": excluding}),
        )
        before = tree_snapshot(gallery)

        code, output = _rename(gallery, "backpacking", "hiking")

        assert code == 1
        assert "Day hikes" in output
        assert tree_snapshot(gallery) == before

    def test_refuses_an_activity_nothing_has(self, gallery: Path) -> None:
        code, output = _rename(gallery, "hike", "hiking")

        assert code == 1
        assert 'Nothing has the activity "hike"' in output

    @pytest.mark.parametrize("new", [" ", "hike"], ids=["empty", "same"])
    def test_refuses_no_new_name(self, gallery: Path, new: str) -> None:
        assert _rename(gallery, "hike", new)[0] == 2

    def test_refuses_a_file_it_would_have_to_rewrite(self, gallery: Path) -> None:
        album, _ = make_gallery_album(gallery, "2024-07-14 - Lake")
        path = activities_path(album)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "activities: [{type: hike}, {type: hiking}]\n",
            encoding="utf-8",
        )

        code, output = _rename(gallery, "hike", "hiking")

        assert code == 1
        assert "Edit it by hand" in output
