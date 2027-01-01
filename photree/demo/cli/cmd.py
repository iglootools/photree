"""The ``photree demo`` command group, which renders sample output for development."""

import tempfile
from collections.abc import Callable
from pathlib import Path
from textwrap import dedent
from typing import Annotated

import typer
from rich.panel import Panel
from rich.syntax import Syntax
from rich.text import Text

from photree.album.batch.output import importer as batch_import_output
from photree.album.check.output import (
    album as album_output,
    troubleshoot as troubleshoot_output,
)
from photree.album.check.output.album import format_integrity_checks
from photree.album.check.testkit import (
    INTEGRITY_FAILURES,
    INTEGRITY_OK,
    PREFLIGHT_FAILURES,
    PREFLIGHT_OK,
    PREFLIGHT_STD,
)
from photree.album.cli.stats_output import format_album_stats, format_albums_stats
from photree.album.fix.output import rm_upstream_summary
from photree.album.importer import output as importer_output
from photree.album.importer.testkit import SeedResult, seed_demo
from photree.album.importer.testkit.preflight import (
    IC_CHECK_OK,
    IC_CHECK_WARNINGS,
    PREFLIGHT_FAILURES as IMPORT_PREFLIGHT_FAILURES,
    PREFLIGHT_OK as IMPORT_PREFLIGHT_OK,
)
from photree.album.importer.testkit.validation import VALIDATION_ERRORS
from photree.album.stats.testkit import ALBUM_STATS, ALBUMS_STATS
from photree.clihelpers.console import console, err_console
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path

app = typer.Typer(
    name="demo",
    help="Demo commands for development.",
    no_args_is_help=True,
)


# The samples below render fixed paths: a fixed working directory (outside
# them, so they print as given) keeps the output the same wherever it runs.
_SAMPLE_CWD = Path("/home/demo")


def _panel(title: str, content: str) -> None:
    console.print(
        Panel(
            content,
            title=f"[bold]{title}[/bold]",
            title_align="left",
            border_style="cyan",
            padding=(0, 1),
            expand=False,
        ),
    )
    console.print()


# (title, render) pairs, rendered lazily so ``photree --help`` does not build
# every sample. Grouped by the module whose output functions they exercise.
_SAMPLES: tuple[tuple[str, Callable[[], str]], ...] = (
    (
        "fix_output.rm_upstream_summary()",
        lambda: rm_upstream_summary(
            heic_jpeg=2,
            heic_browsable=3,
            heic_rendered=5,
            heic_orig=6,
            mov_rendered=1,
            mov_orig=1,
        ),
    ),
    (
        "album_output.format_integrity_checks (all ok)",
        lambda: format_integrity_checks(INTEGRITY_OK),
    ),
    (
        "album_output.format_integrity_checks (failures)",
        lambda: format_integrity_checks(INTEGRITY_FAILURES),
    ),
    (
        "album_output.format_album_preflight_checks (ios, all ok)",
        lambda: album_output.format_album_preflight_checks(
            PREFLIGHT_OK,
            album_dir="/path/to/album",
        ),
    ),
    (
        "album_output.format_album_preflight_checks (ios, failures)",
        lambda: album_output.format_album_preflight_checks(
            PREFLIGHT_FAILURES,
            album_dir="/path/to/album",
        ),
    ),
    (
        "album_output.format_album_preflight_checks (other)",
        lambda: album_output.format_album_preflight_checks(
            PREFLIGHT_STD,
            album_dir="/path/to/album",
        ),
    ),
    (
        "troubleshoot_output.format_album_preflight_troubleshoot (failures)",
        lambda: (
            troubleshoot_output.format_album_preflight_troubleshoot(
                PREFLIGHT_FAILURES,
                album_dir="/path/to/album",
            )
            or "(none)"
        ),
    ),
    (
        (
            "troubleshoot_output.format_album_preflight_troubleshoot"
            " (all ok — returns None)"
        ),
        lambda: (
            troubleshoot_output.format_album_preflight_troubleshoot(
                PREFLIGHT_OK,
                album_dir="/path/to/album",
            )
            or "(none)"
        ),
    ),
    (
        "importer_output.import_tasks_check (ok)",
        lambda: importer_output.import_tasks_check(
            Path("/albums/trip-paris"),
            found=True,
            cwd=_SAMPLE_CWD,
        ),
    ),
    (
        "importer_output.import_tasks_check (not found)",
        lambda: importer_output.import_tasks_check(
            Path("/albums/trip-paris"),
            found=False,
            cwd=_SAMPLE_CWD,
        ),
    ),
    (
        "importer_output.import_tasks_check (empty)",
        lambda: importer_output.import_tasks_check(
            Path("/albums/trip-paris"),
            found=True,
            empty=True,
            cwd=_SAMPLE_CWD,
        ),
    ),
    (
        "importer_output.import_tasks_troubleshoot",
        lambda: importer_output.import_tasks_troubleshoot(
            Path("/albums/trip-paris"),
            cwd=_SAMPLE_CWD,
        ),
    ),
    (
        "importer_output.image_capture_dir_check_output (not found)",
        lambda: importer_output.image_capture_dir_check_output(
            Path("~/Pictures/iPhone"),
            found=False,
            cwd=_SAMPLE_CWD,
        ),
    ),
    (
        "importer_output.image_capture_dir_check_output (warnings)",
        lambda: importer_output.image_capture_dir_check_output(
            Path("~/Pictures/iPhone"),
            found=True,
            check=IC_CHECK_WARNINGS,
            cwd=_SAMPLE_CWD,
        ),
    ),
    (
        "importer_output.image_capture_dir_check_output (ok)",
        lambda: importer_output.image_capture_dir_check_output(
            Path("~/Pictures/iPhone"),
            found=True,
            check=IC_CHECK_OK,
            cwd=_SAMPLE_CWD,
        ),
    ),
    (
        "importer_output.image_capture_dir_check_output (preflight skipped)",
        lambda: importer_output.image_capture_dir_check_output(
            Path("~/Pictures/iPhone"),
            found=True,
            preflight_skipped=True,
            cwd=_SAMPLE_CWD,
        ),
    ),
    (
        "importer_output.image_capture_dir_troubleshoot()",
        lambda: importer_output.image_capture_dir_troubleshoot(IC_CHECK_WARNINGS),
    ),
    (
        "importer_output.format_preflight_checks (all ok)",
        lambda: importer_output.format_preflight_checks(
            IMPORT_PREFLIGHT_OK,
            cwd=_SAMPLE_CWD,
        ),
    ),
    (
        "importer_output.format_preflight_checks (failures)",
        lambda: importer_output.format_preflight_checks(
            IMPORT_PREFLIGHT_FAILURES,
            cwd=_SAMPLE_CWD,
        ),
    ),
    (
        "importer_output.format_preflight_troubleshoot (failures)",
        lambda: (
            importer_output.format_preflight_troubleshoot(
                IMPORT_PREFLIGHT_FAILURES,
                cwd=_SAMPLE_CWD,
            )
            or "(none)"
        ),
    ),
    (
        "importer_output.format_preflight_troubleshoot (all ok — returns None)",
        lambda: (
            importer_output.format_preflight_troubleshoot(
                IMPORT_PREFLIGHT_OK,
                cwd=_SAMPLE_CWD,
            )
            or "(none)"
        ),
    ),
    (
        "batch_import_output.batch_summary()",
        lambda: batch_import_output.batch_summary(imported=5, skipped=2),
    ),
    (
        "importer_output.validation_errors()",
        lambda: importer_output.validation_errors("trip-paris", VALIDATION_ERRORS),
    ),
    (
        "importer_output.unprocessed_selection_files()",
        lambda: importer_output.unprocessed_selection_files(
            ("IMG_0001.HEIC", "IMG_0002.HEIC"),
        ),
    ),
)


@app.command("output")
def output_cmd() -> None:
    """Display all output/troubleshoot functions with fake data."""
    for title, render in _SAMPLES:
        _panel(title, render())

    console.print("\n[bold cyan]── format_album_stats ──[/bold cyan]\n")
    console.print(format_album_stats(ALBUM_STATS))
    console.print("\n[bold cyan]── format_albums_stats ──[/bold cyan]\n")
    console.print(format_albums_stats(ALBUMS_STATS))


def _summary_panel(result: SeedResult, album_name: str) -> Panel:
    """Aligned label/value table of what was seeded."""
    rows = [
        ("Seed directory", str(result.base_dir)),
        (
            "Image Capture",
            f"image-capture/ ({len(list(result.image_capture_dir.iterdir()))} files)",
        ),
        ("Album", f"{album_name}/"),
        (
            "Selection",
            f"to-import-ios-main/ ({len(list(result.selection_dir.iterdir()))} files)",
        ),
    ]
    label_w = max(len(label) for label, _ in rows)
    summary = Text("\n").join(
        Text.assemble((f"{label:<{label_w}}  ", "bold"), value) for label, value in rows
    )
    return Panel(summary, border_style="blue", padding=(0, 1))


def _demo_commands(base_dir: Path, album_name: str) -> str:
    """Copy-pasteable shell walkthrough of the seeded demo."""
    return dedent(f"""\
        DEMO="{base_dir}"
        IC="$DEMO/image-capture"
        ALBUM="$DEMO/{album_name}"
        SHARE="$DEMO/share"

        # Show the demo directory structure (brew install tree)
        tree "$DEMO"

        # Browse the Image Capture source directory
        ls "$IC"

        # Browse the album selection
        ls "$ALBUM/to-import-ios-main"

        cd "$ALBUM"

        # Import from Image Capture
        photree album import -s "$IC"

        # Browse the album after import
        tree .

        # Check album integrity
        photree album check

        # Export to a shared directory
        mkdir -p "$SHARE" && touch "$SHARE/.photree-share"
        photree album export --share-dir "$SHARE" --album-layout browsable-jpg

        # Show the album tree after export
        tree .""")


def _commands_panel(result: SeedResult, album_name: str) -> Panel:
    return Panel(
        Syntax(
            _demo_commands(result.base_dir, album_name),
            "bash",
            theme="monokai",
            background_color="default",
            word_wrap=True,
        ),
        title="[bold]Try[/bold]",
        border_style="green",
        padding=(0, 1),
    )


def _is_non_empty_dir(path: Path) -> bool:
    return path.is_dir() and any(path.iterdir())


@app.command("seed")
def seed_cmd(
    ctx: typer.Context,
    base_dir: Annotated[
        Path | None,
        typer.Option(
            "--base-dir",
            "-d",
            help="Directory to create the demo in. Default: creates a temp directory.",
            file_okay=False,
            callback=expand_user_path(resolve=False, file_okay=False),
        ),
    ] = None,
    album_name: Annotated[
        str,
        typer.Option(
            "--album-name",
            help="Album name.",
        ),
    ] = "2024-06-15 - Demo Album",
    *,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Seed into a --base-dir that is not empty, overwriting files.",
        ),
    ] = False,
) -> None:
    """Generate a demo environment with Image Capture files and an album."""
    runtime = runtime_of(ctx)
    if base_dir is not None and _is_non_empty_dir(base_dir) and not force:
        err_console.print(
            f"{relative_path(base_dir, runtime.cwd())} is not empty: seeding "
            "would overwrite files with the demo's names.\n"
            "Re-run with --force to seed into it anyway, or pick a new directory.",
            markup=False,
        )
        raise typer.Exit(code=1)
    resolved_base = (
        base_dir
        if base_dir is not None
        else Path(tempfile.mkdtemp(prefix="photree-demo-"))
    )
    result = seed_demo(
        resolved_base,
        album_name=album_name,
        which=runtime.which,
    )
    console.print(_summary_panel(result, album_name))
    console.print(_commands_panel(result, album_name))
