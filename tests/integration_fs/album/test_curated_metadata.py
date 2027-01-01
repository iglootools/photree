"""Changing the kind and the activities of an album in its ``curated/``."""

from pathlib import Path

import pytest

from photree.album.store.curated import (
    AlbumKind,
    activities_path,
    curated_metadata_path,
    load_curated_metadata,
    remove_activities,
    set_album_kind,
)
from photree.foundation.activity import Activity
from photree.foundation.curated_text import CuratedLayoutError
from photree.foundation.metadata_io import InvalidMetadataError
from tests.testkit import write_file


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (None, "kind: miscellaneous\n"),
        (
            "# Mine\nkind: event  # sure\nnote: x\n",
            "# Mine\nkind: miscellaneous  # sure\nnote: x\n",
        ),
        ("note: x", "note: x\nkind: miscellaneous\n"),
        ("kind: miscellaneous # same\n", "kind: miscellaneous # same\n"),
    ],
    ids=["no-file", "other-kind", "no-kind", "there-already"],
)
def test_sets_the_kind(tmp_path: Path, before: str | None, after: str) -> None:
    path = curated_metadata_path(tmp_path)
    if before is not None:
        write_file(path, before)

    set_album_kind(tmp_path, AlbumKind.MISCELLANEOUS)

    assert path.read_text(encoding="utf-8") == after
    assert load_curated_metadata(tmp_path).kind is AlbumKind.MISCELLANEOUS


def test_an_unknown_kind_is_an_error(tmp_path: Path) -> None:
    write_file(curated_metadata_path(tmp_path), "kind: random\n")

    with pytest.raises(InvalidMetadataError):
        load_curated_metadata(tmp_path)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (
            (
                "activities:\n- type: walk\n  why: >-\n    a long\n    story\n"
                "# about the meal\n- type: meal\nmeasured: 3\n"
            ),
            "activities:\n# about the meal\n- type: meal\nmeasured: 3\n",
        ),
        (
            "activities:\n  - type: meal\n  - type: walk\n\n# later\nnote: x\n",
            "activities:\n  - type: meal\n\n# later\nnote: x\n",
        ),
        (
            "activities:  # seen\n- type: walk\n  basis: photo",
            "activities: []  # seen\n",
        ),
        ("activities:\n- type: meal\n", "activities:\n- type: meal\n"),
    ],
    ids=["first", "last", "only-one", "not-there"],
)
def test_removes_an_activity(tmp_path: Path, before: str, after: str) -> None:
    write_file(activities_path(tmp_path), before)

    remove_activities(tmp_path, [Activity("walk")])

    assert activities_path(tmp_path).read_text(encoding="utf-8") == after


def test_refuses_to_remove_from_a_list_on_one_line(tmp_path: Path) -> None:
    text = "activities: [{type: walk}, {type: meal}]\n"
    write_file(activities_path(tmp_path), text)

    with pytest.raises(CuratedLayoutError):
        remove_activities(tmp_path, [Activity("walk")])

    assert activities_path(tmp_path).read_text(encoding="utf-8") == text
