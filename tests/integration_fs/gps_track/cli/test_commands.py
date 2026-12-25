import csv
import io
from pathlib import Path

from photree.common.fs import temp_path
from photree.foundation.metadata_io import write_yaml
from photree.gallery.leftovers import find_gallery_temp_files
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.store.metadata import load_gps_track_metadata
from tests.fakes import invoke_cli, real_exiftool_runtime
from tests.testkit import (
    make_album_with_exif_mismatch,
    make_gallery,
    make_gps_track,
    tree_snapshot,
    write_file,
)


def _run(*args: str | Path, exit_code: int = 0) -> str:
    result = invoke_cli([str(a) for a in args], runtime=real_exiftool_runtime())
    assert result.exit_code == exit_code, result.output
    return result.output


def _import(file: Path, track: Path, *extra: str, exit_code: int = 0) -> str:
    args = ("gps-track", "import", file, "-t", track, "--source", "oregon-550")
    return _run(*args, *extra, exit_code=exit_code)


class TestImport:
    def test_creates_the_track_and_keeps_the_file_name(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        file = tmp_path / "Track_LAKE.GPX"
        write_file(file, "recorded")
        track = gallery / "gps-tracks/2024/2024-07-14 - Lake"

        output = _import(file, track)

        metadata = load_gps_track_metadata(track)
        assert metadata is not None
        [(recording_id, recording)] = metadata.recordings.items()
        assert (recording.file, recording.source) == ("Track_LAKE.GPX", "oregon-550")
        assert (track / "Track_LAKE.GPX").read_text(encoding="utf-8") == "recorded"
        assert file.exists()
        assert format_gps_track_external_id(metadata.id) in output
        assert format_gps_recording_external_id(recording_id) in output
        assert "Track_LAKE.GPX (oregon-550)" in _run("gps-track", "show", "-t", track)

    def test_adds_a_second_recording_and_keeps_the_ids(self, tmp_path: Path) -> None:
        track, before = make_gps_track(tmp_path, "2024-07-14", files=["strava.fit"])
        file = tmp_path / "a.gpx"
        write_file(file)

        _import(file, track)

        after = load_gps_track_metadata(track)
        assert after is not None
        assert after.id == before.id
        assert before.recordings.items() <= after.recordings.items()
        assert len(after.recordings) == 2

    def test_never_replaces_a_recording(self, tmp_path: Path) -> None:
        track, _ = make_gps_track(tmp_path, "2024-07-14 - Lake", files=["a.gpx"])
        file = tmp_path / "a.gpx"
        write_file(file, "other")
        before = tree_snapshot(track)

        assert "already exists" in _import(file, track, exit_code=1)
        assert tree_snapshot(track) == before

    def test_refuses_a_bad_name_and_a_bad_source(self, tmp_path: Path) -> None:
        file = tmp_path / "a.gpx"
        write_file(file)

        _import(file, tmp_path / "Lake", exit_code=1)
        _run(
            *("gps-track", "import", file, "-t", tmp_path / "2024-07-14"),
            *("--source", "Oregon 550"),
            exit_code=2,
        )

        assert {p.name for p in tmp_path.iterdir()} == {"a.gpx"}

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        file = tmp_path / "a.gpx"
        write_file(file)

        output = _import(file, tmp_path / "2024-07-14", "--dry-run")

        assert output.startswith("[dry-run] Would create")
        assert not (tmp_path / "2024-07-14").exists()


class TestSingle:
    def test_init_refresh_and_check(self, tmp_path: Path) -> None:
        track = tmp_path / "2024-07-14 - Lake"
        write_file(track / "oregon-550.gpx")

        assert "gps-tracks init" in _run("gps-track", "check", "-t", track, exit_code=1)
        _run("gps-track", "refresh", "-t", track, exit_code=1)
        _run("gps-track", "show", "-t", track, exit_code=1)
        assert "Would create" in _run("gps-track", "init", "-t", track, "-n")
        _run("gps-track", "init", "-t", track)
        assert "already" in _run("gps-track", "init", "-t", track, exit_code=1)
        write_file(track / "strava.fit")
        assert "has no ID" in _run("gps-track", "check", "-t", track, exit_code=1)
        output = _run("gps-track", "refresh", "-t", track, "--source", "strava")
        assert "ID given to strava.fit" in output
        _run("gps-track", "check", "-t", track)


class TestGallery:
    def test_init_refresh_and_check(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        assert "No GPS tracks" in _run("gps-tracks", "check", "-g", gallery)
        track = gallery / "gps-tracks/2024/2024-07-14 - Lake"
        write_file(track / "oregon-550.gpx")

        _run("gps-tracks", "check", "-g", gallery, exit_code=1)
        assert "Would initialize 1" in _run("gps-tracks", "init", "-g", gallery, "-n")
        assert "Initialized 1" in _run("gps-tracks", "init", "-g", gallery)
        assert "Initialized 0" in _run("gps-tracks", "init", "-g", gallery)
        write_file(track / "strava.fit")
        assert "1 new recording(s)" in _run("gps-tracks", "refresh", "-g", gallery)
        write_file(track / "watch.tcx")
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
            files=["oregon-550.gpx", "strava.fit"],
        )

        output = _run("gallery", "list-gps-tracks", "-g", gallery, "-o", "csv")

        rows = list(csv.DictReader(io.StringIO(output)))
        assert [(r["part"], r["title"], r["file"]) for r in rows] == [
            ("01", "Lake", "oregon-550.gpx"),
            ("01", "Lake", "strava.fit"),
        ]
        assert {r["id"] for r in rows} == {format_gps_track_external_id(metadata.id)}
        assert "Found 1 GPS track(s)" in _run(
            *("gallery", "list-gps-tracks", "-g", gallery),
        )

    def test_finds_what_a_killed_import_left(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        track, _ = make_gps_track(gallery, "2024-07-14 - Lake")
        temp = temp_path(track / "strava.fit")
        write_file(temp)

        assert find_gallery_temp_files(gallery) == (temp,)
