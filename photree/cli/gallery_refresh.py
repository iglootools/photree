"""
The gallery refresh an album command ends with: ``Runtime.refresh_gallery``.

It lives here because the commands that need it sit below ``gallery/``, and
only the root CLI may import every command group.
"""

import typer

from photree.album.output import format_os_error
from photree.albums.batchcli.refresh import run_batch_refresh
from photree.cli.domain_errors import DOMAIN_ERRORS, format_domain_error
from photree.clihelpers.console import err_console
from photree.clihelpers.runtime import GalleryRefreshRequest, Runtime
from photree.gallery.cli.refresh_ops import refresh_gallery_data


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
    cwd = runtime.cwd()
    try:
        if request.albums:
            run_batch_refresh(
                list(request.albums),
                None,
                force_browsable=request.rebuild,
                runtime=runtime,
            )
        refresh_gallery_data(request.gallery_dir, cwd)
    except typer.Exit as exc:
        return exc.exit_code == 0
    except DOMAIN_ERRORS as exc:
        err_console.print(format_domain_error(exc, cwd), markup=False)
        return False
    except OSError as exc:
        err_console.print(format_os_error(exc, cwd), markup=False)
        return False
    return True
