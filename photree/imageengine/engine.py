"""What every image engine does, whichever program or library it uses."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, override

from photree.common.sysdeps import SystemDependency


@dataclass(frozen=True)
class ImageSize:
    """The size of an image, in pixels."""

    width: int
    height: int


class ImageEngineError(OSError):
    """
    An engine could not read or convert the image at *path*.

    *detail* is what the program or the library said. It subclasses
    :class:`OSError` so the per-file batch loops (which catch ``OSError``)
    record the failure instead of aborting the directory. It is a plain class
    rather than a frozen dataclass: Python assigns ``__traceback__`` on
    exceptions as they propagate (e.g. through a ``@contextmanager``), which a
    frozen dataclass turns into ``FrozenInstanceError``.
    """

    def __init__(self, *, path: Path, detail: str) -> None:
        """Build the error from the image and what was said of it."""
        self.path = path
        self.detail = detail
        super().__init__(self.__str__())

    @override
    def __str__(self) -> str:
        """Return the image's name and what was said of it."""
        return f"{self.path.name}: {self.detail}"


class UnsupportedImageError(ImageEngineError):
    """
    The image at *path* is in a format, or a variant of one, *engine* cannot read.

    Nothing is known to be wrong with the image: another engine, or a later
    release of this one, may convert it. *engine* is its
    :attr:`ImageEngine.identity`.
    """

    def __init__(self, *, path: Path, detail: str, engine: str) -> None:
        """Build the error from the image, what was said of it and the engine."""
        self.engine = engine
        super().__init__(path=path, detail=detail)


class ImageEngine(Protocol):
    """
    A way to convert images.

    Its methods are called from several threads at once. Each raises
    :class:`ImageEngineError` for an image it cannot convert, and
    :class:`UnsupportedImageError` when the image is not at fault.
    """

    @property
    def identity(self) -> str:
        """
        Return the name of the engine, with all that decides what it can read.

        It is recorded with the images the engine does not support, which are
        tried again once the identity is another.
        """
        ...

    @property
    def formats(self) -> frozenset[str]:
        """Return the extensions, such as ``.heic``, it converts to JPEG."""
        ...

    @property
    def programs(self) -> tuple[SystemDependency, ...]:
        """Return the external programs the engine runs."""
        ...

    def convert_to_jpeg(self, src: Path, dst: Path) -> None:
        """Write *src* to *dst* as a JPEG of the same size, with its EXIF metadata."""
        ...

    def write_thumbnail(
        self,
        src: Path,
        dst: Path,
        *,
        max_dimension: int,
    ) -> ImageSize:
        """
        Write *src* to *dst* as a small JPEG, and return the size of *src*.

        The longest side is *max_dimension* at most, and never longer than that of
        *src*.
        """
        ...

    def convert_to_heic(self, src: Path, dst: Path) -> None:
        """Write *src* to *dst* as HEIC, for the demo data."""
        ...
