import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from photree.album.faces import detect
from photree.album.faces.protocol import EMBEDDING_DIM
from photree.album.store.media_source import MediaKey
from photree.imageengine.engine import ImageSize
from photree.imageengine.sips import get_dimensions
from tests.fakes import FakeFace


@dataclass(frozen=True)
class _FaceWith106Landmarks(FakeFace):
    """A face as insightface returns it when the 106-point model also runs."""

    landmark_2d_106: np.ndarray  # noqa: DC06 -- what photree must not read


class _OneFaceDetector:
    def __init__(self, face: FakeFace) -> None:
        self.face = face

    def get(self, img: np.ndarray) -> list[Any]:  # noqa: ARG002 - FaceDetector's signature
        return [self.face]


def _thumbnail(tmp_path: Path) -> Path:
    path = tmp_path / "0410.jpg"
    cv2.imwrite(str(path), np.zeros((48, 64, 3), dtype=np.uint8))
    return path


@pytest.mark.skipif(shutil.which("sips") is None, reason="sips is part of macOS")
class TestGenerateThumbnail:
    @pytest.mark.parametrize(
        ("original", "thumbnail"),
        [((3200, 2400), (1600, 1200)), ((640, 480), (640, 480))],
        ids=["shrinks", "never-enlarges"],
    )
    def test_size(
        self,
        tmp_path: Path,
        original: tuple[int, int],
        thumbnail: tuple[int, int],
    ) -> None:
        src, dst = tmp_path / "IMG_0410.jpg", tmp_path / "thumbs" / "0410.jpg"
        width, height = original
        cv2.imwrite(str(src), np.zeros((height, width, 3), dtype=np.uint8))

        result = detect.generate_thumbnail(MediaKey("0410"), src.name, src, dst)

        assert (result.orig_width, result.orig_height) == original
        assert get_dimensions(dst) == ImageSize(*thumbnail)


class TestDetectFacesLandmarks:
    def test_landmarks_are_the_detector_keypoints(self, tmp_path: Path) -> None:
        """Regression: the 106-point contour's first five points were stored."""
        kps = np.arange(10, dtype=np.float32).reshape(5, 2)
        face = _FaceWith106Landmarks(
            det_score=0.9,
            bbox=np.array([1, 2, 30, 40], dtype=np.float32),
            kps=kps,
            embedding=np.ones(EMBEDDING_DIM, dtype=np.float32),
            landmark_2d_106=np.full((106, 2), -1.0, dtype=np.float32),
        )

        result = detect.detect_faces(
            MediaKey("0410"),
            _thumbnail(tmp_path),
            _OneFaceDetector(face),
        )

        (detected,) = result.faces
        np.testing.assert_array_equal(detected.landmarks, kps)


class TestMemoizedFaceAnalyzerFactory:
    def test_loads_lazily_and_caches(self) -> None:
        calls = 0
        sentinel = object()

        def _fake_create(model_name: str) -> Any:  # noqa: ANN401 - stands in for insightface's untyped FaceAnalysis
            nonlocal calls
            calls += 1
            assert model_name == "buffalo_l"
            return sentinel

        factory = detect.memoized_face_analyzer_factory(create=_fake_create)
        # Not built until first invocation.
        assert calls == 0

        first = factory()
        second = factory()

        assert first is sentinel
        assert second is sentinel
        assert calls == 1  # loaded once, shared across calls


class TestSelectProviders:
    def test_keeps_preferred_order_when_all_available(self) -> None:
        available = [
            "CoreMLExecutionProvider",
            "AzureExecutionProvider",
            "CPUExecutionProvider",
        ]
        assert detect.select_providers(available) == [
            "CoreMLExecutionProvider",
            "CPUExecutionProvider",
        ]

    def test_drops_coreml_when_unavailable(self) -> None:
        """On Linux, requesting CoreML makes onnxruntime warn once per model."""
        available = ["AzureExecutionProvider", "CPUExecutionProvider"]
        assert detect.select_providers(available) == ["CPUExecutionProvider"]


class TestIsOrtDeviceDiscoveryNoise:
    def test_matches_pci_bus_id_warning(self) -> None:
        line = (
            "2026-10-09 23:37:02.762 [W:onnxruntime:Default, device_discovery.cc:134"
            ' GetPciBusId] Skipping pci_bus_id for PCI path at "/sys/devices/x"\n'
        )
        assert detect.is_ort_device_discovery_noise(line)

    def test_keeps_other_onnxruntime_output(self) -> None:
        line = "[E:onnxruntime:Default, inference_session.cc:1] model load failed\n"
        assert not detect.is_ort_device_discovery_noise(line)
