import csv
import io
from pathlib import Path

from photree.common.fs import temp_path
from photree.foundation.metadata_io import write_yaml
from photree.gallery.leftovers import find_gallery_temp_files
from photree.gps_track.id import (
    format_gps_track_external_id,
)
from tests.fakes import invoke_cli, real_exiftool_runtime
from tests.testkit import (
    make_album_with_exif_mismatch,
    make_gallery,
    make_gps_track,
    write_file,
    write_recording,
)


def _run(*args: str | Path, exit_code: int = 0) -> str:
    result = invoke_cli([str(a) for a in args], runtime=real_exiftool_runtime())
    assert result.exit_code == exit_code, result.output
    return result.output


class TestSingle:
    def test_init_refresh_and_check(self, tmp_path: Path) -> None:
        track = tmp_path / "2024-07-14 - Lake"
        write_recording(track / "lake.gpx", "2024-07-14")

        assert "gps-tracks init" in _run("gps-track", "check", "-t", track, exit_code=1)
        _run("gps-track", "refresh", "-t", track, exit_code=1)
        _run("gps-track", "show", "-t", track, exit_code=1)
        assert "Would create" in _run("gps-track", "init", "-t", track, "-n")
        _run("gps-track", "init", "-t", track)
        assert "already" in _run("gps-track", "init", "-t", track, exit_code=1)
        write_recording(track / "lake.fit", "2024-07-14")
        assert "has no ID" in _run("gps-track", "check", "-t", track, exit_code=1)
        output = _run("gps-track", "refresh", "-t", track)
        assert "ID given to lake.fit" in output
        _run("gps-track", "check", "-t", track)


class TestGallery:
    def test_init_refresh_and_check(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        assert "No GPS tracks" in _run("gps-tracks", "check", "-g", gallery)
        track = gallery / "gps-tracks/2024/2024-07-14 - Lake"
        write_recording(track / "lake.gpx", "2024-07-14")

        _run("gps-tracks", "check", "-g", gallery, exit_code=1)
        assert "Would initialize 1" in _run("gps-tracks", "init", "-g", gallery, "-n")
        assert "Initialized 1" in _run("gps-tracks", "init", "-g", gallery)
        assert "Initialized 0" in _run("gps-tracks", "init", "-g", gallery)
        write_recording(track / "lake.fit", "2024-07-14")
        assert "1 new recording(s)" in _run("gps-tracks", "refresh", "-g", gallery)
        write_recording(track / "lake.tcx", "2024-07-14")
        assert "1 new recording(s)" in _run("gallery", "refresh", "-g", gallery)
        _run("gps-tracks", "check", "-g", gallery)

    def test_loose_file_fails_the_check(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        write_file(gallery / "gps-tracks/2024/hike.gpx")

        output = _run("gps-tracks", "check", "-g", gallery, exit_code=1)

        assert "not in a GPS track" in output

    def test_gallery_check_reports_a_broken_link(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        album = make_album_with_exif_mismatch(gallery / "albums/2024")
        _, metadata = make_gps_track(gallery, "2024-07-14 - Lake")
        activities = album / ".photree/curated/activities.yaml"
        activities.parent.mkdir()
        track_id = format_gps_track_external_id(metadata.id)

        write_yaml(activities, {"recorded": [{"gps-track": track_id}]})
        check = ("gallery", "check", "-g", gallery, "--no-check-exif-date-match")
        linked = _run(*check)
        write_yaml(activities, {"recorded": [{"gps-track": "gps-track_gone"}]})
        broken = _run(*check, exit_code=1)

        assert "links to" not in linked
        assert "links to gps-track_gone, which no GPS track has" in broken

    def test_list_has_a_csv_row_per_recording(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, metadata = make_gps_track(
            gallery,
            "2024-07-14 - 01 - Lake",
            files=["lake.fit", "lake.gpx"],
        )

        output = _run("gallery", "list-gps-tracks", "-g", gallery, "-o", "csv")

        rows = list(csv.DictReader(io.StringIO(output)))
        assert [
            (r["file"], r["activities"], r["distance_km"], r["start"]) for r in rows
        ] == [
            ("lake.fit", "hiking", "5.0", "2024-07-14T07:30:00-06:00"),
            ("lake.gpx", "hiking", "2.2", "2024-07-14T07:30:00-06:00"),
        ]
        assert {r["id"] for r in rows} == {format_gps_track_external_id(metadata.id)}
        assert "Found 1 GPS track(s)" in _run(
            *("gallery", "list-gps-tracks", "-g", gallery),
        )

    def test_finds_what_a_killed_import_left(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        track, _ = make_gps_track(gallery, "2024-07-14 - Lake")
        temp = temp_path(track / "hill.gpx")
        write_file(temp)

        assert find_gallery_temp_files(gallery) == (temp,)
