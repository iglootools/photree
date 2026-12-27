import csv
import io
import zipfile
from datetime import timedelta
from pathlib import Path

from photree.common.fs import temp_path
from photree.foundation.metadata_io import write_yaml
from photree.gallery.leftovers import find_gallery_temp_files
from photree.gps_track.id import format_gps_track_external_id
from photree.gps_track.store.discovery import discover_gps_tracks
from photree.gps_track.store.metadata import (
    load_gps_track_metadata,
    save_gps_track_metadata,
)
from tests.fakes import invoke_cli, real_exiftool_runtime
from tests.gps_files import write_gpx
from tests.testkit import (
    HIKE_START,
    make_album_with_exif_mismatch,
    make_gallery,
    make_gps_track,
    tree_snapshot,
    write_file,
    write_recording,
)


def _run(*args: str | Path, exit_code: int = 0) -> str:
    result = invoke_cli([str(a) for a in args], runtime=real_exiftool_runtime())
    assert result.exit_code == exit_code, result.output
    return result.output


class TestImport:
    def test_each_recording_gets_a_track_named_after_it(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        hike = write_recording(tmp_path / "123_ACTIVITY.fit")
        evening = write_recording(tmp_path / "b.gpx", HIKE_START + timedelta(hours=9))
        run = ("gps-tracks", "import", hike, evening, "-g", gallery)

        planned = _run(*run, "-n")
        assert not (gallery / "gps-tracks").exists()
        output = _run(*run)

        tracks = discover_gps_tracks(gallery)
        assert [t.relative_to(gallery).as_posix() for t in tracks] == [
            "gps-tracks/2024/20240714T133000Z - hiking - 1h00 - 5.0km - 300m",
            "gps-tracks/2024/20240714T223000Z - hiking - 0h20 - 2.2km - 100m",
        ]
        assert (tracks[0] / hike.name).read_bytes() == hike.read_bytes()
        assert hike.exists()
        for track in tracks:
            assert track.name in planned
            assert track.name in output
        _run("gps-tracks", "check", "-g", gallery)

    def test_a_known_recording_is_not_kept_twice(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        hike = write_recording(tmp_path / "123_ACTIVITY.fit")
        archive = tmp_path / "123.zip"
        with zipfile.ZipFile(archive, "w") as file:
            file.write(hike, "../../other-name.fit")
        _run("gps-tracks", "import", archive, "-g", gallery)
        before = tree_snapshot(gallery / "gps-tracks")

        output = _run("gps-tracks", "import", hike, hike, "-g", gallery)

        assert output.count("already in") == 2
        assert tree_snapshot(gallery / "gps-tracks") == before
        [track] = discover_gps_tracks(gallery)
        assert (track / "other-name.fit").exists()

    def test_another_apps_copy_joins_the_track(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        track, before = make_gps_track(gallery)
        strava = write_gpx(tmp_path / "a/lake.gpx", HIKE_START, creator="Strava")
        other = write_gpx(tmp_path / "b/lake.gpx", HIKE_START, creator="Other")

        _run("gps-tracks", "import", strava, other, "-g", gallery)

        assert discover_gps_tracks(gallery) == [track]
        after = load_gps_track_metadata(track)
        assert after is not None
        assert after.id == before.id
        assert [r.file for r in after.recordings.values()] == [
            "lake.gpx",
            "lake - 02.gpx",
            "lake - 03.gpx",
        ]
        assert {r.source for r in after.recordings.values()} == {
            "Trail 100",
            "Strava",
            "Other",
        }

    def test_refuses_what_is_no_recording_and_imports_the_rest(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        files = [
            write_recording(tmp_path / "good.fit"),
            write_gpx(tmp_path / "route.gpx", None),
            tmp_path / "notes.txt",
            tmp_path / "bad.zip",
            tmp_path / "half.zip",
            tmp_path / "more.zip",
        ]
        write_file(files[2])
        write_file(files[3])
        with zipfile.ZipFile(files[4], "w") as file:
            file.writestr("bad.fit", b"data")
            file.write(write_recording(tmp_path / "x.fit", HIKE_START.replace(day=2)))
        with zipfile.ZipFile(files[5], "w") as file:
            file.write(tmp_path / "x.fit", "x.fit")
            file.writestr("photo.jpg", b"data")

        output = _run("gps-tracks", "import", *files, "-g", gallery, exit_code=1)

        assert "route.gpx: does not say when" in output
        assert "notes.txt: not a FIT" in output
        assert "bad.zip: damaged" in output
        assert "half.zip: damaged" in output
        assert "more.zip: holds files that are not recordings" in output
        assert len(discover_gps_tracks(gallery)) == 1


class TestSingle:
    def test_init_refresh_and_check(self, tmp_path: Path) -> None:
        track = tmp_path / "20240714T133000Z"
        write_recording(track / "lake.gpx")

        assert "gps-tracks init" in _run("gps-track", "check", "-t", track, exit_code=1)
        _run("gps-track", "refresh", "-t", track, exit_code=1)
        _run("gps-track", "show", "-t", track, exit_code=1)
        assert "Would create" in _run("gps-track", "init", "-t", track, "-n")
        _run("gps-track", "init", "-t", track)
        assert "already" in _run("gps-track", "init", "-t", track, exit_code=1)
        write_recording(track / "lake.fit")
        assert "has no ID" in _run("gps-track", "check", "-t", track, exit_code=1)
        output = _run("gps-track", "refresh", "-t", track)
        assert "ID given to lake.fit" in output
        shown = _run("gps-track", "show", "-t", track)
        assert "2024-07-14 07:30 to 2024-07-14 08:30, hiking, 5.0 km, 300 m up" in shown


class TestGallery:
    def test_init_refresh_and_check(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        assert "No GPS tracks" in _run("gps-tracks", "check", "-g", gallery)
        track = gallery / "gps-tracks/2024/20240714T133000Z"
        write_recording(track / "lake.gpx")

        _run("gps-tracks", "check", "-g", gallery, exit_code=1)
        assert "Would initialize 1" in _run("gps-tracks", "init", "-g", gallery, "-n")
        assert "Initialized 1" in _run("gps-tracks", "init", "-g", gallery)
        assert "Initialized 0" in _run("gps-tracks", "init", "-g", gallery)
        write_recording(track / "lake.fit")
        assert "1 new recording(s)" in _run("gps-tracks", "refresh", "-g", gallery)
        [named] = track.parent.iterdir()
        assert named.name == f"{track.name} - hiking - 0h20 - 2.2km - 100m"
        write_recording(named / "copy.gpx")
        assert "1 new recording(s)" in _run("gallery", "refresh", "-g", gallery)
        _run("gps-tracks", "check", "-g", gallery)

    def test_refresh_names_a_track_after_its_recordings(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        track, metadata = make_gps_track(gallery)
        old = track.rename(track.with_name("2024-07-14 - Lake"))
        corrected = metadata.model_copy(update={"activities": ("snowshoeing",)})
        save_gps_track_metadata(old, corrected)
        assert "gps-tracks refresh" in _run(
            *("gps-tracks", "check", "-g", gallery),
            exit_code=1,
        )

        assert "-> 20240714T" in _run("gps-tracks", "refresh", "-g", gallery, "-n")
        assert old.exists()
        _run("gps-tracks", "refresh", "-g", gallery)

        [named] = track.parent.iterdir()
        assert named.name == track.name.replace("hiking", "snowshoeing")
        assert load_gps_track_metadata(named) == corrected
        _run("gps-tracks", "check", "-g", gallery)

    def test_loose_file_fails_the_check(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        write_file(gallery / "gps-tracks/2024/hike.gpx")

        output = _run("gps-tracks", "check", "-g", gallery, exit_code=1)

        assert "not in a GPS track" in output

    def test_gallery_check_reports_a_broken_link(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        album = make_album_with_exif_mismatch(gallery / "albums/2024")
        _, metadata = make_gps_track(gallery)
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
        track, _ = make_gps_track(gallery)
        temp = temp_path(track / "hill.gpx")
        write_file(temp)

        assert find_gallery_temp_files(gallery) == (temp,)
