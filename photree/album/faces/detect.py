"""
InsightFace wrapper — face detection, alignment, and embedding extraction.

Handles thumbnail generation via ``sips`` and feeds resized JPEGs to
InsightFace for analysis. Supports CoreML execution provider on M-series
Macs for Neural Engine acceleration.
"""

import contextlib
import io
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from photree.album.faces.model import (
    DownloadFn,
    ModelChecksumError,
    ModelDownloadError,
    download_url,
    ensure_model,
    resolve_model_archive,
)
from photree.album.faces.protocol import DEFAULT_MODEL_NAME, THUMB_MAX_DIMENSION
from photree.common.native_stderr import filter_native_stderr
from photree.common.sips import get_dimensions, resize_to_jpeg


def is_ort_device_discovery_noise(line: str) -> bool:
    """
    Match onnxruntime's ``GetPciBusId`` warning.

    onnxruntime creates its native environment, at WARNING severity, when the
    module is imported — before ``set_default_logger_severity`` can be called.
    Device discovery then warns about PCI paths it does not recognize, such as
    the Hyper-V ones on GitHub-hosted runners. Harmless, but printed once per
    photree invocation that loads the face analyzer.
    """
    return "device_discovery" in line and "GetPciBusId" in line


# insightface and onnxruntime ship no type information, so each import, and each call
# whose signature pyright infers with Unknown parts, carries a suppression.
if TYPE_CHECKING:
    # Annotations only: the CLI imports this module at startup, and numpy and
    # insightface belong to the face ML stack it must not load.
    import numpy as np
    from insightface.app import FaceAnalysis  # pyright: ignore[reportMissingTypeStubs]

# A zero-argument factory that produces a prepared :class:`FaceAnalysis`, or a
# test fake. Face detection is injected as a *factory* (not an instance) so the
# ~300 MB model loads lazily — only once a refresh actually has images to
# process — and so a single instance can be shared across albums in a batch.
type FaceAnalyzerFactory = Callable[[], FaceDetector]


class InsightFace(Protocol):
    """
    The part of an insightface ``Face`` photree reads without ``getattr``.

    The landmarks and the normalized embedding depend on the models loaded, so
    they are read with ``getattr`` and a fallback.
    """

    embedding: np.ndarray


class FaceDetector(Protocol):
    """Finds the faces in an image: a prepared :class:`FaceAnalysis`, or a test fake."""

    def get(self, img: np.ndarray) -> list[Any]:
        """Return insightface ``Face`` objects (dicts with attribute access)."""
        ...


_PREFERRED_PROVIDERS = ("CoreMLExecutionProvider", "CPUExecutionProvider")

ANALYSIS_MODULES = ("detection", "recognition")
"""
The insightface models :func:`create_face_analyzer` loads.

Detection gives the box, score and 5-point keypoints, recognition the
embedding: all photree stores. ``buffalo_l``'s other models (gender and age,
106-point and 3D 68-point landmarks) would run on every face for nothing.
"""


def select_providers(available: list[str]) -> list[str]:
    """
    Return the preferred execution providers that are actually available.

    onnxruntime warns once per model (five for ``buffalo_l``) when asked for a
    provider it does not have, e.g. CoreML on Linux. Requesting only available
    providers keeps that noise out of the output.
    """
    return [p for p in _PREFERRED_PROVIDERS if p in available]


def create_face_analyzer(
    model_name: str = DEFAULT_MODEL_NAME,
    *,
    root: Path | None = None,
    download: DownloadFn = download_url,
) -> FaceAnalysis:
    """
    Create and prepare an InsightFace :class:`FaceAnalysis` instance.

    Prefers ``CoreMLExecutionProvider`` (M-series Neural Engine) with
    fallback to ``CPUExecutionProvider``.

    The model archive (~300 MB) is downloaded on first use into *root*
    (``~/.insightface`` by default) and checked against its pinned sha256
    before insightface sees it (:func:`~photree.album.faces.model.ensure_model`);
    later calls load it from there (a few seconds). Raises
    :class:`~photree.album.faces.model.ModelChecksumError` on a mismatch, and
    :class:`~photree.album.faces.model.ModelDownloadError` when the download
    fails or stalls.
    """
    model_root = root if root is not None else Path("~/.insightface").expanduser()
    ensure_model(model_root, resolve_model_archive(model_name), download=download)

    # Imported here, not at module level: insightface and onnxruntime take
    # ~0.5 s to import, which every CLI invocation would otherwise pay.
    with filter_native_stderr(is_ort_device_discovery_noise):
        import onnxruntime  # pyright: ignore[reportMissingTypeStubs]  # noqa: PLC0415 - ML stack, kept out of CLI startup
        from insightface.app import FaceAnalysis  # pyright: ignore[reportMissingTypeStubs]  # noqa: PLC0415 - ML stack, kept out of CLI startup

    # Suppress insightface's verbose stdout (model loading messages) and
    # FutureWarning from deprecated scikit-image API calls.
    with (
        warnings.catch_warnings(),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        warnings.filterwarnings("ignore", category=FutureWarning, module="insightface")
        # onnxruntime defines get_available_providers in a try block, and raises
        # the import's error later in __init__, so it is never missing here.
        available = cast("list[str]", onnxruntime.get_available_providers())  # pyright: ignore[reportUnknownMemberType]  # ty: ignore[possibly-missing-attribute]
        app = FaceAnalysis(
            name=model_name,
            root=str(model_root),
            providers=select_providers(available),
            allowed_modules=list(ANALYSIS_MODULES),
        )
        app.prepare(ctx_id=0, det_size=(640, 640))  # pyright: ignore[reportUnknownMemberType]
    return app


def memoized_face_analyzer_factory(
    model_name: str = DEFAULT_MODEL_NAME,
    *,
    create: Callable[[str], FaceAnalysis] = create_face_analyzer,
) -> FaceAnalyzerFactory:
    """
    Return a factory that builds the analyzer once and caches it.

    The composition root (CLI) injects this into the import/refresh pipeline.
    The model loads on the first call (i.e. when a source actually has images
    to detect) and the same instance is reused on every subsequent call, so a
    batch refresh shares one analyzer and a no-op refresh loads nothing.

    *create* builds the analyzer; tests pass a fake instead of loading the model.
    A model archive that failed its checksum or its download is not downloaded
    again for every album of a batch: the factory raises the same error on each
    later call.
    """
    cached: FaceAnalysis | None = None
    model_error: ModelChecksumError | ModelDownloadError | None = None

    def factory() -> FaceAnalysis:
        nonlocal cached, model_error
        if model_error is not None:
            raise model_error
        if cached is None:
            try:
                cached = create(model_name)
            except (ModelChecksumError, ModelDownloadError) as exc:
                model_error = exc
                raise
        return cached

    return factory


@dataclass(frozen=True)
class ThumbnailResult:
    """
    A thumbnail ready for detection, with the pixel size of its original.

    The thumbnail's own size is read from the decoded image at detection,
    rather than here, which would cost a ``sips`` run per thumbnail.
    """

    key: str
    file_name: str
    thumb_path: Path
    orig_width: int
    orig_height: int


type MakeThumbnailFn = Callable[[str, str, Path, Path], ThumbnailResult]
"""Writes the thumbnail of ``(key, file_name, src, dst)``, as generate_thumbnail."""


def generate_thumbnail(
    key: str,
    file_name: str,
    src: Path,
    dst: Path,
    *,
    max_dimension: int = THUMB_MAX_DIMENSION,
) -> ThumbnailResult:
    """Generate a resized JPEG thumbnail via ``sips``."""
    dst.parent.mkdir(parents=True, exist_ok=True)

    orig_width, orig_height = get_dimensions(src)

    resize_to_jpeg(src, dst, max_dimension=max_dimension)

    return ThumbnailResult(
        key=key,
        file_name=file_name,
        thumb_path=dst,
        orig_width=orig_width,
        orig_height=orig_height,
    )


@dataclass(frozen=True)
class DetectedFace:
    """One face found in an image: detection score, box, landmarks and embedding."""

    key: str
    face_index: int
    det_score: float
    bbox: np.ndarray  # (4,) float32
    landmarks: np.ndarray  # (5, 2) float32
    embedding: np.ndarray  # (512,) float32


@dataclass(frozen=True)
class FaceDetectionResult:
    """The faces found in one thumbnail, and the thumbnail's pixel size."""

    faces: list[DetectedFace]
    thumb_width: int
    thumb_height: int


class UnreadableThumbnailError(OSError):
    """
    OpenCV could not decode or process a thumbnail.

    The file is missing, truncated or not an image, or OpenCV rejected its
    pixels during detection.

    Raised rather than returning no faces: an unreadable image must be
    recorded as a detection failure, not as "this photo has no faces".
    """

    def __init__(self, image_path: Path) -> None:
        """Build the error from the path of the unreadable thumbnail."""
        self.image_path = image_path
        super().__init__(f"cannot read image {image_path.name}")


def _face_landmarks(face: InsightFace) -> np.ndarray:
    """
    Return the detector's 5-point keypoints: eyes, nose tip and mouth corners.

    Zeros for a detection model that gives none. The 106-point model's
    landmarks are not these: its first five are points of the face contour.
    """
    import numpy as np  # noqa: PLC0415 - numpy, kept out of CLI startup

    kps = getattr(face, "kps", None)
    return (
        kps.astype(np.float32)
        if kps is not None
        else np.zeros((5, 2), dtype=np.float32)
    )


def _face_embedding(face: InsightFace) -> np.ndarray:
    """Return the L2-normalized embedding when available, else the raw one."""
    import numpy as np  # noqa: PLC0415 - numpy, kept out of CLI startup

    normed = getattr(face, "normed_embedding", None)
    return (normed if normed is not None else face.embedding).astype(np.float32)


def detect_faces(
    key: str,
    image_path: Path,
    analyzer: FaceDetector,
) -> FaceDetectionResult:
    """
    Detect the faces in one image, with no faces when there are none.

    The image's size comes from the decoded pixels, which the detection needs
    anyway. Raises :class:`UnreadableThumbnailError` when the image cannot be
    read, or OpenCV fails on its pixels during detection: ``cv2.error`` is
    not an ``OSError``, and callers that record a per-image failure catch
    only that, so a programming error still surfaces.
    """
    # Imported here, not at module level: cv2 costs ~0.14 s at CLI startup.
    import cv2  # noqa: PLC0415 - ML stack, kept out of CLI startup
    import numpy as np  # noqa: PLC0415 - numpy, kept out of CLI startup

    img = cv2.imread(str(image_path))
    if img is None:
        raise UnreadableThumbnailError(image_path)

    try:
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                category=FutureWarning,
                module="insightface",
            )
            faces = analyzer.get(img)
    except cv2.error as exc:
        raise UnreadableThumbnailError(image_path) from exc

    thumb_height, thumb_width = img.shape[:2]
    return FaceDetectionResult(
        faces=[
            DetectedFace(
                key=key,
                face_index=i,
                det_score=float(face.det_score),
                bbox=face.bbox.astype(np.float32),
                landmarks=_face_landmarks(face),
                embedding=_face_embedding(face),
            )
            for i, face in enumerate(faces)
            if getattr(face, "embedding", None) is not None
        ],
        thumb_width=thumb_width,
        thumb_height=thumb_height,
    )


def thumb_filename(key: str) -> str:
    """Return the thumbnail filename for a media key (e.g. ``"0410.jpg"``)."""
    return f"{key}.jpg"
