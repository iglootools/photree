# Testing

What photree adds to the shared
[testing.md](https://github.com/iglootools/common/blob/main/guidelines/coding/testing.md):
where each test goes, the helpers to build it from, and the patches allowed.
Read it before writing a test. To run the suites, see
[building-and-testing.md](../building-and-testing.md).

<!-- toc -->
**On this page**

- [Suites](#suites)
- [Building blocks](#building-blocks)
- [Rules](#rules)
  - [Mark as weekly what a pull request should not wait for](#mark-as-weekly-what-a-pull-request-should-not-wait-for)
  - [Run a weekly workflow on the branch that changes what it covers](#run-a-weekly-workflow-on-the-branch-that-changes-what-it-covers)
  - [Say what a test needs, never skip it by hand](#say-what-a-test-needs-never-skip-it-by-hand)
- [Patches](#patches)
- [Known gaps](#known-gaps)
<!-- tocstop -->

## Suites

| Suite | Check | What goes in it | Needs |
|---|---|---|---|
| `tests/unit/`, and `tests/iglootools_photree/` for [our own commands](../building-and-testing.md#commands-of-our-own) | `test unit` | Tests that need only memory or a temporary directory | `exiftool`, and what else [the test runtime](../test-runtimes.md) provides |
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

## Rules

### Mark as weekly what a pull request should not wait for

A test marked `weekly` runs only with `--weekly`, which the weekly workflows
pass. Keep the mark for a test that downloads something, or is too slow for
each pull request:

```bash
uv run --no-sync pytest --weekly tests/integration_fs/album/test_real_dng.py
```

**Why:** a pull request would fail whenever the site of the download is down.

**Not checked:** judgement.

### Run a weekly workflow on the branch that changes what it covers

Pull requests run on Linux only. Before the merge, run:

| Change | Workflow |
|---|---|
| `photree/imageengine/` | `gh workflow run test-macos.yml --ref <branch>`, which tests both engines |
| How files are linked, renamed or replaced (`photree/common/`) | `gh workflow run test-wsl2.yml --ref <branch>` |

**Why:** the failure would otherwise show up to a week after the merge.

**Not checked:** judgement.

### Say what a test needs, never skip it by hand

Mark a test that needs more than Python and a directory, such as `exiftool`,
with [what it needs](../test-runtimes.md#what-a-test-needs). Do not skip it with
`skipif` when that is missing.

**Why:** a runtime that loses something would otherwise skip its tests and stay
green.

**Not checked:** judgement.

## Patches

| File | What it replaces | Category | Why | Retires when |
|---|---|---|---|---|
| `tests/integration_fs/album/importer/test_preflight.py` | `PATH`, emptied | (c) | Shows that `run_preflight` never reads `PATH`, which its caller probes | The test is removed |

## Known gaps

Pull requests run on Linux, and no test loads the face model, so a green one
says nothing of these:

| Not covered | Why | What covers it instead |
|---|---|---|
| Conversions by the real `sips`, on a pull request | `sips` is part of macOS, and its tests are skipped elsewhere | The weekly `test-macos.yml`, and `iglootools repo checks preflight` on a Mac |
| Renaming the current directory, on a Windows drive | It [fails there](../test-runtimes.md#the-matrix), and the [installation guide](../installation.md#windows-in-wsl2) says so | Nothing automated |
| Most of the DNG photos that cameras write, anywhere | The tests convert those they write themselves and, weekly, two real ones | Nothing automated |
| Face detection by the real InsightFace model, anywhere | The model is a download of about 288 MB, so tests inject a fake detector | Nothing automated |
