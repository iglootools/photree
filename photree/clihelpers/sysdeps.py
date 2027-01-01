"""
CLI gate for external binary (system dependency) requirements.

Commands that convert images or shell out to ``exiftool`` call
:func:`require_system_deps` before doing any work. Probing up front turns
"every album failed for the same reason, halfway through" into a single
actionable message printed before the first file is touched.
"""

from collections.abc import Iterable
from textwrap import dedent

import typer

from photree.clihelpers.console import console, err_console
from photree.common.output.sysdeps import format_missing_troubleshoot, format_statuses
from photree.common.sysdeps import (
    SystemDependency,
    SystemDependencyStatus,
    WhichFn,
    check_system_dependencies,
    missing_dependencies,
)
from photree.imageengine.engine import ImageEngine

# Requirement sets, named so commands declare intent rather than a binary list.
# Every command's requirement is declared here and nowhere else, so adding a
# binary cannot leave one caller behind.
EXIF_DEPS: tuple[SystemDependency, ...] = (SystemDependency.EXIFTOOL,)


def check_deps(*, refresh_exif_cache: bool) -> tuple[SystemDependency, ...]:
    """
    Return the external binaries a check needs: none, unless it refreshes the cache.

    A check converts no image: the JPEG check only compares file names. exiftool
    is deliberately absent: EXIF validation is optional there and degrades to a
    "checks skipped" line (see internals.md, System Dependencies), which
    ``--refresh-exif-cache`` cannot do.
    """
    return EXIF_DEPS if refresh_exif_cache else ()


def import_deps(
    engine: ImageEngine,
    *,
    skip_heic_to_jpeg: bool = False,
) -> tuple[SystemDependency, ...]:
    """
    External binaries an import converting images with *engine* needs.

    ``exiftool`` is always required: import ends with a derived-data refresh
    that populates the EXIF timestamp cache. The engine's are only needed for the
    HEIC/DNG-to-JPEG conversion that ``--skip-heic-to-jpeg`` opts out of —
    a flag only the album-level import commands offer.
    """
    return EXIF_DEPS if skip_heic_to_jpeg else (*engine.programs, *EXIF_DEPS)


def face_detection_deps(engine: ImageEngine) -> tuple[SystemDependency, ...]:
    """Return the external binaries face detection needs, for its thumbnails."""
    return engine.programs


def refresh_deps(engine: ImageEngine) -> tuple[SystemDependency, ...]:
    """Return the external binaries a refresh needs: *engine*'s and ``exiftool``."""
    return import_deps(engine)


_ABORT_MESSAGE = dedent("""\
    Aborted before starting: install the missing system dependencies above and \
    re-run. Nothing was modified.
    Run 'photree check system' to re-verify.""")


def require_system_deps(
    dependencies: Iterable[SystemDependency],
    *,
    header: str | None = "System Checks:",
    abort_message: str | None = _ABORT_MESSAGE,
    which: WhichFn,
) -> tuple[SystemDependencyStatus, ...]:
    """
    Print dependency check lines, exiting before any work if one is missing.

    Pass ``header=None`` when the caller already printed a section header
    (e.g. the import preflight block, which renders its own checks alongside).
    Pass ``abort_message=None`` when the command *is* the diagnostic
    (``check system``), so it does not tell the user to run itself.

    *which* is the command runtime's (:func:`~photree.clihelpers.runtime.runtime_of`),
    so a test can shape what is installed without touching ``PATH``.
    """
    statuses = check_system_dependencies(dependencies, which=which)
    if header is not None:
        typer.echo(header)
    if statuses:
        console.print(format_statuses(statuses))

    missing = missing_dependencies(statuses)
    if missing:
        typer.echo("")
        err_console.print(format_missing_troubleshoot(missing))
        if abort_message is not None:
            err_console.print(f"\n{abort_message}")
        raise typer.Exit(code=1)

    return statuses
