# Testing

What photree adds to the shared
[testing.md](https://github.com/iglootools/common/blob/main/guidelines/coding/testing.md):
where each test goes, the helpers to build it from, and the patches allowed.
Read it before writing a test. To run the suites, see
[building-and-testing.md](../building-and-testing.md).

## Suites

| Suite | Check | What goes in it | Needs |
|---|---|---|---|
| `tests/unit/`, and `tests/iglootools_photree/` for [our own commands](../building-and-testing.md#commands-of-our-own) | `test unit` | Tests that need only memory or a temporary directory | Nothing; those of the real `sips` and `exiftool` are skipped without them |
| `tests/integration_fs/` | `test integration-fs` | Tests that build albums or galleries on disk, or run the CLI | A filesystem with hard links; the rest as above |

Unit tests run in parallel, so they share no state: each writes under its own
`tmp_path`.

A command's tests go in its slice, such as
`tests/integration_fs/album/cli/test_import_cmd.py`. Only tests that span
slices go in `tests/integration_fs/cli/`.

## Building blocks

| To | Use |
|---|---|
| Run a command | `invoke_cli` in `tests/fakes.py`, never `CliRunner`: it keeps the test off your `PATH`, home and config file |
| Choose what a command finds on the machine, such as a missing binary | `invoke_cli(args, runtime=fake_runtime(...))` |
| Replace an album operation a command runs | `invoke_cli(args, runtime=fake_album_runtime(...))` |
| Run from another directory | the `chdir` fixture |
| Set up files, albums, galleries or collections | the factories in `tests/testkit.py`; when one falls short, add a parameter to it rather than copying it |

When a command needs something new from the machine, add it to `Runtime`
(`photree/clihelpers/runtime.py`), or to `AlbumRuntime`
(`photree/album/cli/runtime.py`) for an album operation.

## Patches

| File | What it replaces | Category | Why | Retires when |
|---|---|---|---|---|
| `tests/integration_fs/album/importer/test_preflight.py` | `PATH`, emptied | (c) | Shows that `run_preflight` never reads `PATH`, which its caller probes | The test is removed |

## Known gaps

CI runs on Linux, and no test loads the face model, so a green pull request says
nothing of these:

| Not covered | Why | What covers it instead |
|---|---|---|
| Conversions by the real `sips`, in CI | `sips` is part of macOS. Its tests are skipped elsewhere, and the others fake it | The same tests, run on a Mac by `iglootools repo checks preflight` |
| Face detection by the real InsightFace model, anywhere | The model is a download of about 288 MB, so tests inject a fake detector | Nothing automated |
