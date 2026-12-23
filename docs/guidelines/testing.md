# Testing

How photree is tested: which suite each test goes in, what the tests are built
from, and the patches they make. Read it before writing a test, or adding a
parameter a test needs to control. The shared rules are
[testing.md](https://github.com/iglootools/common/blob/main/guidelines/coding/testing.md);
how to run each suite is in
[building-and-testing.md](../building-and-testing.md).

## Suites

A test file mirrors the module it tests, `test_<module>.py` at the module's
path. Tests that need nothing but memory or a temporary directory go under
`tests/unit/`; tests that build albums and galleries on disk, or run the CLI,
go under `tests/integration_fs/` (the `test-integration-fs` task; `test-unit`
runs the rest). A slice's CLI tests sit in its `cli/`
(`tests/integration_fs/album/cli/test_import_cmd.py`);
`tests/integration_fs/cli/` keeps only the tests that span slices through the
app.

## Building blocks

Test without patching, with the first that fits, in the order
[testing.md › Control what a test needs](https://github.com/iglootools/common/blob/main/guidelines/coding/testing.md#control-what-a-test-needs-with-a-decider-a-fake-or-a-cheap-real-resource)
sets:

- **Deciders**, such as `import_problems` (album import), `import_failure_of`
  and `import_all_failed` (gallery import), tested with real result objects.
- **The CLI runtime** (`photree/clihelpers/runtime.py`): everything a command
  reads from the machine or the process: `which` (installed binaries), `cwd`,
  `home`, `environ`, the platform config directories, and `cpu_count`;
  `load_config` loads the config file from them. Commands read them with
  `runtime_of(ctx)` and pass the values on; `main()` hands the real one to the
  app, and tests run the CLI with `invoke_cli(args, runtime=...)`, which
  always passes a fake (`ALL_DEPS_RUNTIME` by default); ruff bans
  `CliRunner` everywhere else, so no test reaches the developer's `PATH`,
  home or config file. Below the commands, nothing reads the environment: CLI
  helpers take `cwd` (or the runtime) as a parameter, and a domain function
  that would otherwise read it takes a keyword parameter defaulting to the
  real value (`which=shutil.which`, `load=load_config`,
  `cpu_count=os.cpu_count`) that the command overrides. `cwd` stays the
  process's working directory, since the OS resolves relative arguments
  against it: tests change it with the `chdir` fixture. Album operations a
  command runs are album-level ports, on `AlbumRuntime`
  (`photree/album/cli/runtime.py`), since `clihelpers` sits below `album`:
  `album_runtime_of(ctx)` widens the shared runtime with the real ones.
- **Fakes**, in `tests/fakes.py`: `fake_runtime(*present)` (only *present*
  binaries installed, a home that does not exist, an empty environment, no
  config file), `ALL_DEPS_RUNTIME`, `invoke_cli`, `fake_which`, and
  `fake_album_runtime(*present, run_import=..., refresh=...)`.
- **Factories**, in `tests/testkit.py`: the files, albums, galleries and
  collections a test sets up (`write_file`, `write_files`, `make_album`,
  `make_gallery`, `make_gallery_album`, `make_collection`,
  `make_gallery_collection`, …).

## Rules

### Add a parameter to a factory rather than copying it into a test module

A test module keeps its own setup helper only for a setup no other test
shares.

**Why:** a copied factory drifts from the original when the on-disk layout
changes, and the tests built on the copy keep checking a layout photree no
longer writes.

**Not checked:** judgement.

## Patches

Tests patch only in the cases
[testing.md › Patch only in the three documented cases](https://github.com/iglootools/common/blob/main/guidelines/coding/testing.md#patch-only-in-the-three-documented-cases-and-list-each-one)
allows, enforced as
[python-tooling.md › Enforce the patching rule](https://github.com/iglootools/common/blob/main/guidelines/project-setup/python-tooling.md#enforce-the-patching-rule)
sets up:

| File | What it replaces | Category | Why | Retires when |
|---|---|---|---|---|
| `tests/integration_fs/album/importer/test_preflight.py` | `PATH`, emptied | (c) | The test asserts that `run_preflight` does not read `PATH`, since its caller owns the probing: it takes process-global state away from the developer's machine to show the outcome does not depend on it. | Never, while the test exists: changing the process's `PATH` is the only way to show that a function ignores it. |
