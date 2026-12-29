# Testing

What photree adds to the shared
[testing.md](https://github.com/iglootools/common/blob/main/guidelines/coding/testing.md):
where each test goes, the helpers to build it from, and the patches allowed.
Read it before writing a test. To run the suites, see
[building-and-testing.md](../building-and-testing.md).

## Suites

| Suite | What goes in it |
|---|---|
| `tests/unit/` | Tests that need only memory or a temporary directory |
| `tests/iglootools_photree/` | Tests of [our own commands](../building-and-testing.md#commands-of-our-own) |
| `tests/integration_fs/` | Tests that build albums or galleries on disk, or run the CLI |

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
