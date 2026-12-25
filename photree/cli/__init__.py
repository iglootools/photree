"""The ``photree`` console entry point and its root command group."""

import sys
from collections.abc import Callable

from photree.cli.app import app
from photree.cli.collections_update import plan_collections_update
from photree.cli.domain_errors import DOMAIN_ERRORS, format_domain_error
from photree.cli.gallery_refresh import refresh_changed_albums, refresh_changed_gallery
from photree.clihelpers.config_errors import format_config_error
from photree.clihelpers.console import err_console
from photree.clihelpers.runtime import Runtime
from photree.common.output.sysdeps import format_missing_troubleshoot
from photree.common.sysdeps import MissingSystemDependencyError
from photree.config import ConfigError

__all__ = ["app", "main"]


def main(*, run: Callable[..., object] = app, runtime: Runtime | None = None) -> None:
    """
    Run the console entry point.

    Runs *run* (the app) with *runtime* (the real one by default) as every
    command's ``ctx.obj``, turning the domain errors no command handled into a
    message and an exit code instead of a traceback.
    """
    resolved = (
        runtime
        if runtime is not None
        else Runtime(
            refresh_gallery=refresh_changed_gallery,
            refresh_albums=refresh_changed_albums,
            plan_collections_update=plan_collections_update,
        )
    )
    try:
        run(obj=resolved)
    except MissingSystemDependencyError as exc:
        # Safety net for code paths not fronted by require_system_deps: without
        # it a missing binary surfaces as an unhandled traceback.
        err_console.print(str(exc), markup=False)
        err_console.print("")
        err_console.print(format_missing_troubleshoot(exc.missing))
        sys.exit(1)
    except DOMAIN_ERRORS as exc:
        err_console.print(format_domain_error(exc, resolved.cwd()), markup=False)
        sys.exit(1)
    except ConfigError as exc:
        # Safety net for config reads not handled by the command: an invalid
        # config file is a configuration error (exit 2), not a traceback.
        err_console.print(format_config_error(exc), markup=False)
        sys.exit(2)
