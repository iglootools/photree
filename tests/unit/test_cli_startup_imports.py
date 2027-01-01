"""
Regression test: starting the CLI must not load the libraries used lazily.

insightface, cv2, faiss and sklearn together used to add ~0.5 s to every
``photree`` invocation, including ``--version``. They are imported lazily by
the face pipeline; this test catches a module-level import creeping back in.
Those of an image engine are missing on macOS, where it would fail.
"""

import subprocess
import sys

LAZY_MODULES = (
    "insightface",
    "onnxruntime",
    "cv2",
    "faiss",
    "sklearn",
    "scipy",
    "numpy",
    "PIL",
    "pillow_heif",
    "rawpy",
)


def test_importing_cli_does_not_load_lazy_libraries() -> None:
    # A fresh interpreter: this test process may already have imported them.
    script = (
        "import sys, photree.cli\n"
        f"print(','.join(m for m in {LAZY_MODULES!r} if m in sys.modules))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == ""
