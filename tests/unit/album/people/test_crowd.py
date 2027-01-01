from pathlib import Path

import numpy as np

from photree.album.faces.store import FaceData, data_path, save_face_data
from photree.album.people.crowd import count_people_seen
from photree.album.people.register import people_path
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE
from tests.testkit import write_file

_CLEAR = (0.9, 80)
_DOUBTFUL = (0.5, 80)
_FAR = (0.9, 20)


def _faces(album: Path, faces: dict[str, list[tuple[float, int]]]) -> None:
    """Save the score and width of the faces of each image."""
    found = [(key, *face) for key, listed in faces.items() for face in listed]
    n = len(found)
    save_face_data(
        album,
        DEFAULT_MEDIA_SOURCE,
        FaceData(
            keys=np.array([key for key, _, _ in found], dtype=np.str_),
            face_indices=np.arange(n, dtype=np.int32),
            det_scores=np.array([score for _, score, _ in found], dtype=np.float32),
            bboxes=np.array([[0, 0, w, w] for *_, w in found], dtype=np.float32),
            landmarks=np.zeros((n, 5, 2), dtype=np.float32),
            embeddings=np.zeros((n, 512), dtype=np.float32),
        ),
    )


def _names(album: Path, count: int) -> None:
    entries = "".join(f"- person: person_{i}\n" for i in range(count))
    write_file(people_path(album), f"people:\n{entries}")


def test_an_album_that_tells_of_nobody(tmp_path: Path) -> None:
    assert count_people_seen(tmp_path) == 0


def test_counts_the_clear_faces_of_the_fullest_photo(tmp_path: Path) -> None:
    _faces(
        tmp_path,
        {"0001": [_CLEAR] * 2, "0002": [*[_CLEAR] * 3, _DOUBTFUL, _FAR]},
    )

    assert count_people_seen(tmp_path) == 3


def test_counts_the_names_when_there_are_more(tmp_path: Path) -> None:
    _faces(tmp_path, {"0001": [_CLEAR] * 2})
    _names(tmp_path, 4)

    assert count_people_seen(tmp_path) == 4


def test_no_clear_face_and_no_name(tmp_path: Path) -> None:
    _faces(tmp_path, {"0001": [_FAR]})

    assert count_people_seen(tmp_path) == 0


def test_a_face_file_it_cannot_read_leaves_the_names(tmp_path: Path) -> None:
    write_file(data_path(tmp_path, DEFAULT_MEDIA_SOURCE), "not an archive")
    _names(tmp_path, 2)

    assert count_people_seen(tmp_path) == 2
