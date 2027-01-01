"""The warning about unsupported images that the commands refreshing albums share."""

from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

from photree.album.check.output.derived import unsupported_images_report
from photree.album.derived.unsupported import find_unsupported_images
from photree.clihelpers.console import err_console
from photree.common.fs import relative_path


def warn_unsupported_images(albums: Iterable[Path], cwd: Path) -> None:
    """
    Print the images of *albums* that the image engine could not read, if any.

    For the end of a command that refreshed *albums*. It is no failure, so the
    command still succeeds.
    """
    images = [
        replace(image, directory=str(relative_path(album / image.directory, cwd)))
        for album in albums
        for image in find_unsupported_images(album)
    ]
    if images:
        err_console.print(f"\n{unsupported_images_report(images)}")
