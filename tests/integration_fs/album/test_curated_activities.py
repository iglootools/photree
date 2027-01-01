"""Adding activities to an album's ``curated/activities.yaml``."""

from pathlib import Path

import pytest

from photree.album.store.curated import activities_path, add_activities
from photree.foundation.activity import Activity
from photree.foundation.curated_text import CuratedLayoutError


def _write(album_dir: Path, text: str) -> Path:
    path = activities_path(album_dir)
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_creates_the_file(tmp_path: Path) -> None:
    add_activities(tmp_path, [Activity("hiking"), Activity("canoeing")])

    assert activities_path(tmp_path).read_text(encoding="utf-8") == (
        'activities:\n- type: "hiking"\n- type: "canoeing"\n'
    )


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (
            "# Mine\nactivities:  # seen\n  - type: walk  # short\n",
            (
                '# Mine\nactivities:  # seen\n  - type: "hiking"\n'
                "  - type: walk  # short\n"
            ),
        ),
        ("activities: []\nnote: x\n", 'activities:\n- type: "hiking"\nnote: x\n'),
        ("note: x", 'note: x\nactivities:\n- type: "hiking"\n'),
        ("activities:\n- type: hiking\n", "activities:\n- type: hiking\n"),
    ],
    ids=["list", "empty-list", "no-list", "there-already"],
)
def test_keeps_what_the_file_says(tmp_path: Path, before: str, after: str) -> None:
    path = _write(tmp_path, before)

    add_activities(tmp_path, [Activity("hiking")])

    assert path.read_text(encoding="utf-8") == after


def test_refuses_a_layout_it_would_have_to_rewrite(tmp_path: Path) -> None:
    text = "activities: [{type: walk}]\n"
    path = _write(tmp_path, text)

    with pytest.raises(CuratedLayoutError):
        add_activities(tmp_path, [Activity("hiking")])

    assert path.read_text(encoding="utf-8") == text
