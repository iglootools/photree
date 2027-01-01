"""
The image engine of macOS, which runs its ``sips`` program.

All commands are argument lists rather than shell strings, to avoid quoting
issues.
"""

import subprocess
from dataclasses import dataclass
from pathlib import Path

from photree.common.sysdeps import SystemDependency
from photree.imageengine.engine import ImageEngineError, ImageSize


class SipsError(ImageEngineError):
    """
    A ``sips`` invocation failed.

    ``subprocess`` captures sips' diagnostics on the ``CalledProcessError``'s
    ``stderr`` attribute, which ``str(exc)`` does not print — so the one line
    explaining the failure never reached the user. This carries it in the
    message and as structured data.
    """

    def __init__(self, *, path: Path, returncode: int, stderr: str) -> None:
        """Build the error from the image, sips' exit code and its stderr."""
        self.returncode = returncode
        self.stderr = stderr
        super().__init__(
            path=path,
            detail=stderr.strip() or f"sips exited {returncode}",
        )


@dataclass(frozen=True)
class SipsEngine:
    """Converts images with ``sips``."""

    @property
    def identity(self) -> str:
        """Return ``sips``, which has no version of its own."""
        return "sips"

    @property
    def formats(self) -> frozenset[str]:
        """Return the extensions of the formats the engine converts to JPEG."""
        return frozenset({".heic", ".heif", ".dng"})

    @property
    def programs(self) -> tuple[SystemDependency, ...]:
        """Return ``sips``, the one program the engine runs."""
        return (SystemDependency.SIPS,)

    def convert_to_jpeg(self, src: Path, dst: Path) -> None:
        """Write *src* to *dst* as a JPEG, with its EXIF metadata."""
        _run(["sips", "-s", "format", "jpeg", str(src), "--out", str(dst)], path=src)

    def write_thumbnail(
        self,
        src: Path,
        dst: Path,
        *,
        max_dimension: int,
    ) -> ImageSize:
        """
        Write *src* to *dst* as a small JPEG, and return the size of *src*.

        ``sips`` would enlarge an image smaller than *max_dimension*, hence the
        size read first.
        """
        size = get_dimensions(src)
        _run(
            [
                "sips",
                "-s",
                "format",
                "jpeg",
                "--resampleHeightWidthMax",
                str(min(max_dimension, max(size.width, size.height))),
                str(src),
                "--out",
                str(dst),
            ],
            path=src,
        )
        return size

    def convert_to_heic(self, src: Path, dst: Path) -> None:
        """Write *src* to *dst* as HEIC."""
        _run(["sips", "-s", "format", "heic", str(src), "--out", str(dst)], path=src)


def _run(args: list[str], *, path: Path) -> subprocess.CompletedProcess[str]:
    """Run a sips command, raising :class:`SipsError` with its stderr on failure."""
    result = subprocess.run(
        args,
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise SipsError(path=path, returncode=result.returncode, stderr=result.stderr)
    return result


def get_dimensions(path: Path) -> ImageSize:
    """Return the size of an image file, as ``sips`` reads it."""
    result = _run(
        ["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
        path=path,
    )
    # The first output line is the file path (which may itself contain ":"),
    # so only the indented "key: value" property lines are parsed.
    props = {
        key.strip(): value.strip()
        for key, sep, value in (
            line.strip().partition(":") for line in result.stdout.splitlines()[1:]
        )
        if sep
    }
    try:
        return ImageSize(int(props["pixelWidth"]), int(props["pixelHeight"]))
    except (KeyError, ValueError) as exc:
        raise SipsError(
            path=path,
            returncode=result.returncode,
            stderr=f"could not read pixel dimensions from sips output: {exc}",
        ) from exc
