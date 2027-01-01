"""What the GPS tracks of a gallery say was done in the albums linked to them."""

from pathlib import Path

import pytest

from photree.album.store.curated import activities_path
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.links import load_album_activities
from photree.gps_track.store.metadata import save_gps_track_metadata
from tests.testkit import make_gallery, make_gallery_album, make_gps_track, write_file


@pytest.mark.parametrize("links_to_recording", [False, True])
@pytest.mark.parametrize(
    ("recorded", "written", "expected"),
    [
        (("walk", "cycling"), None, {"meal", "walk", "cycling"}),
        (("walk",), ("hiking",), {"meal", "hiking"}),
        (("walk",), (), {"meal"}),
    ],
    ids=["as-recorded", "corrected", "corrected-to-none"],
)
def test_what_the_user_wrote_replaces_what_was_recorded(
    tmp_path: Path,
    recorded: tuple[str, ...],
    written: tuple[str, ...] | None,
    expected: set[str],
    *,
    links_to_recording: bool,
) -> None:
    gallery = make_gallery(tmp_path)
    track_dir, metadata = make_gps_track(gallery)
    [(recording_id, recording)] = metadata.recordings.items()
    save_gps_track_metadata(
        track_dir,
        metadata.model_copy(
            update={
                "activities": written,
                "recordings": {
                    recording_id: recording.model_copy(update={"activities": recorded}),
                },
            },
        ),
    )
    album, album_id = make_gallery_album(gallery, "2024-07-14 - Dinner")
    link = (
        format_gps_recording_external_id(recording_id)
        if links_to_recording
        else format_gps_track_external_id(metadata.id)
    )
    write_file(
        activities_path(album),
        f"activities: [{{type: meal}}]\nrecorded: [{{gps-track: {link}}}]\n",
    )

    assert load_album_activities(gallery, {album_id: album}) == {album_id: expected}
