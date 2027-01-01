"""
The refreshes an album command ends with, as ports of ``Runtime``.

``refresh_gallery`` is for the gallery holding the albums, ``refresh_albums`` for
albums outside any. They live here because the commands that need them sit below
``gallery/`` and ``album/batch/``, and only the root CLI may import every command group.
"""

from collections.abc import Callable
from pathlib import Path

import typer

from photree.album.batch.batchcli.refresh import run_batch_refresh
from photree.album.output import format_os_error
from photree.cli.domain_errors import DOMAIN_ERRORS, format_domain_error
from photree.clihelpers.console import err_console
from photree.clihelpers.runtime import GalleryRefreshRequest, Runtime
from photree.gallery.cli.refresh_ops import run_gallery_refresh


def refresh_changed_gallery(
    runtime: Runtime,
    request: GalleryRefreshRequest,
) -> bool:
    """
    Refresh the albums of *request*, then the data of the gallery holding them.

    The gallery's other albums are left alone, unlike ``gallery refresh``.
    Every failure is reported here and returned as ``False``, never raised: the
    command that changed the albums has its own outcome still to report, and an
    unrelated problem of the gallery must not hide it.
    """
    return _succeeds(
        lambda: run_gallery_refresh(
            request.gallery_dir,
            request.albums or None,
            force_browsable=request.rebuild,
            runtime=runtime,
        ),
        runtime.cwd(),
    )


def refresh_changed_albums(runtime: Runtime, albums: tuple[Path, ...]) -> bool:
    """
    Refresh *albums*, which no gallery manages.

    Failures are reported and returned as :func:`refresh_changed_gallery` does.
    """
    return _succeeds(
        lambda: run_batch_refresh(list(albums), None, runtime=runtime),
        runtime.cwd(),
    )


def _succeeds(refresh: Callable[[], None], cwd: Path) -> bool:
    """Run *refresh*, reporting its failure; return whether it succeeded."""
    try:
        refresh()
    except typer.Exit as exc:
        return exc.exit_code == 0
    except DOMAIN_ERRORS as exc:
        err_console.print(format_domain_error(exc, cwd), markup=False)
        return False
    except OSError as exc:
        err_console.print(format_os_error(exc, cwd), markup=False)
        return False
    return True
