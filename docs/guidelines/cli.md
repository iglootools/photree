# CLI Conventions

How photree's command-line layer applies the shared
[cli.md](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md):
its command hierarchy, the helpers that implement the shared rules, and where
CLI code ends and the domain begins.
[README.md](README.md#area-conventions) lists the paths these
conventions govern; read this before changing any of them, or adding a command
anywhere.

<!-- toc -->
**On this page**

- [Commands](#commands)
  - [Scope each command by its group: album, albums or gallery](#scope-each-command-by-its-group-album-albums-or-gallery)
  - [Offer the standard operations under the same names at every scope](#offer-the-standard-operations-under-the-same-names-at-every-scope)
- [Options](#options)
  - [Declare options through `clihelpers`](#declare-options-through-clihelpers)
  - [Write listings through `clihelpers/sink.py`](#write-listings-through-clihelperssinkpy)
  - [Offer no JSON output yet](#offer-no-json-output-yet)
- [Output](#output)
  - [Print through photree's consoles and progress bars](#print-through-photrees-consoles-and-progress-bars)
  - [Render errors and output with photree's helpers](#render-errors-and-output-with-photrees-helpers)
- [Errors and Exit Codes](#errors-and-exit-codes)
  - [Map each failure to the shared exit codes, and print its fix](#map-each-failure-to-the-shared-exit-codes-and-print-its-fix)
  - [Declare and check system dependencies through `sysdeps`](#declare-and-check-system-dependencies-through-sysdeps)
- [The CLI and the Domain](#the-cli-and-the-domain)
  - [Resolve the gallery in the CLI layer, and pass the value in](#resolve-the-gallery-in-the-cli-layer-and-pass-the-value-in)
  - [Split a batch operation into command, wrapper and handler](#split-a-batch-operation-into-command-wrapper-and-handler)
  - [Gate gallery-wide changes on the light check, and run the full check on request](#gate-gallery-wide-changes-on-the-light-check-and-run-the-full-check-on-request)
<!-- tocstop -->

## Commands

### Scope each command by its group: album, albums or gallery

Commands act at one of three scopes (see `docs/usage.md`):

| Scope | Pattern | Resolution | Example |
|-------|---------|------------|---------|
| **Single item** | `album <op>`, `collection <op>` | `--album-dir`/`--collection-dir` (default: `.`) | `album check` |
| **Batch** | `albums <op>`, `collections <op>` | `--dir` (scan) or `--album-dir`/`--collection-dir` (repeatable) | `albums check` |
| **Gallery** | `gallery <op>` | `--gallery-dir` or resolved from cwd via `.photree/gallery.yaml` | `gallery check` |

**Why:** a user moves from one album to a batch to the whole gallery by changing
the group, not by learning new commands.

**Not checked:** judgement.

- Gallery commands are the recommended entry point. Batch commands don't
  require a gallery. Single-item commands operate on one directory.
- `albums merge` takes `--album-dir` only, never `--dir`: a scan could merge
  albums the user did not mean to.
- Nested sub-commands are `typer.Typer` sub-apps (`gallery metadata set`,
  `collection metadata set`, `collection period add`,
  `gallery people group add`).

### Offer the standard operations under the same names at every scope

photree's verbs, as
[cli.md › Give the same operation the same verb in every command group](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#give-the-same-operation-the-same-verb-in-every-command-group)
asks:

| Operation | Purpose | Available at |
|-----------|---------|-------------|
| `init` | Create metadata | album, albums, collection, gallery, gps-track, gps-tracks |
| `show` | Display metadata | album, collection, gallery, gps-track |
| `check` | Validate integrity | album, albums, collection, collections, gallery, gps-track, gps-tracks |
| `refresh` | Update derived metadata | album, albums, gallery, gps-track, gps-tracks |
| `import` | Import content | album, albums, collection, collections, gallery, gps-tracks |
| `fix` | Repair issues | album, albums, gallery |
| `list` / `list-*` | List items with optional CSV | albums, gallery |
| `stats` | Aggregated disk usage and content statistics | album, albums, gallery |
| `metadata set` | Update settings after init | collection, gallery |
| `split` | Cut one item into several | album |
| `merge` | Put several items into one | albums |

**Why:** a new entity type then reuses this vocabulary, for the shared rule's
reason.

**Not checked:** judgement.

- **A command on one album, collection or GPS track has a form on several, and
  the reverse**, unless the other has no use for it.
  `tests/unit/test_command_pairs.py` lists each exception with its reason, and
  fails on one it does not list: `collection init` sets the members and the
  lifecycle of one collection, so `collections` has no `init`.

## Options

### Declare options through `clihelpers`

The shared option rules, as photree implements them:

- **Directory options**: `--album-dir -a`, `--collection-dir -c`,
  `--gallery-dir -g`, `--dir -d` (scan base).
- **Shared options** are the `<NAME>_OPTION` constants of
  `clihelpers/options.py` (`DRY_RUN_OPTION`, `CHECKSUM_OPTION`,
  `LINK_MODE_OPTION`), as
  [cli.md › Declare an option several commands share once](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#declare-an-option-several-commands-share-once-with-the-same-flags-everywhere)
  asks.
- **Path options** expand `~` with the `expand_user_path` callback (or
  `expand_user_paths` for a repeatable option) of `clihelpers/paths.py`, as
  [python.md › Expand `~` in the option's callback](https://github.com/iglootools/common/blob/main/guidelines/coding/python.md#expand--in-the-options-callback-then-check-and-resolve-the-path)
  describes.
- **Options that exclude each other** are checked in the command body, which
  raises `usage_error(...)` from `clihelpers/usage.py`: it prints to stderr and
  exits 2.
- **Dry run** is `DRY_RUN_OPTION`. Its label comes from
  `common.output.formatting.format_dry_run`, which takes `dry_run` so a
  formatter words its line as hypothetical. The label is a Rich tag: print the
  line with `markup=True` through `console.print`, or Rich drops it.

**Why:** one helper per option keeps its flag, check and help the same in every
command that takes it.

**Not checked:** judgement.

### Write listings through `clihelpers/sink.py`

The listing commands select `human` (the default) or `csv` with `-o/--output`,
and write to a file with `-f/--file FILE`, as
[cli.md › Select the output format](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#select-the-output-format-with--o--output-and-write-a-file-with--f--file)
asks, without its `json` format, a
[documented exception](#offer-no-json-output-yet):

- `-o/--output` is the shared `OUTPUT_FORMAT_OPTION`, an `OutputFormat` enum.
- `-f/--file` is `OUTPUT_FILE_OPTION`, for every format: write the output with
  `write_text` and `write_csv` from `clihelpers/sink.py`, never with
  `typer.echo`, which also closes the file.

**Why:** the rules on what a machine format may print are then kept in one
place.

**Not checked:** judgement.

### Offer no JSON output yet

Overrides
[cli.md › Select the output format with `-o/--output`, and write a file with `-f/--file`](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#select-the-output-format-with--o--output-and-write-a-file-with--f--file),
which asks every command that prints a result for `-o/--output json`: no photree
command offers JSON. The listing commands (`albums list` and `list-media`,
`album list-media`, `gallery list-albums`, `list-media`, `list-collections` and
`list-gps-tracks`) take `-o/--output` with `human` and `csv` only. `album`,
`albums` and `gallery stats`, `album`, `collection` and `gallery show`, the
`check` commands, `check system` and `import-check` have no format selection and
print for a human only.

**Why:** photree's results are albums and media on disk, which a script reads
directly, and a listing it needs to process comes as CSV. A JSON format is a
schema scripts come to depend on, and photree's result models still change
from release to release.

**Retires when:** photree's 1.0 release, which freezes the CLI: before it,
`json` joins `OutputFormat`, every command named above takes
`-o/--output human|json`, and the listing commands keep `csv`.

## Output

### Print through photree's consoles and progress bars

photree's form of
[cli.md › Output](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#output):

- **Consoles** (`clihelpers/console.py`): `console` for the result,
  `err_console` for errors and troubleshooting, `typer.echo()` for plain
  unformatted text.

- **Symbols** (`common/output/formatting.py`): `CHECK`, `WARNING` and `CROSS`.

- **Progress bars** (`clihelpers/progress.py`), context managers chosen by the
  operation:

  | Class | When to use | Output |
  |-------|------------|--------|
  | `SilentProgressBar` | Per-file operations where individual results are not needed | Spinner + count |
  | `FileProgressBar` | Per-file operations where each file gets a result line | `✓`/`✗` per file |
  | `StageProgressBar` | Multi-stage sequential operations (import, refresh) | `✓` per stage |
  | `BatchProgressBar` | Per-item batch operations (albums, collections) | `✓`/`✗`/`⚠` per item |

  ```python
  with BatchProgressBar(
      total=len(items), description="Checking", done_description="check"
  ) as progress:
      for item in items:
          progress.on_start(item.name)
          progress.on_end(item.name, success=True)
  ```

- **A step with no count** (resolving the album list, building an index) runs
  under `run_with_spinner`; album resolution in `albums/batchcli/resolution.py`
  already does.

- A bar labels its step "Checking..." while it runs, then "✓ check" or
  "✗ check".

**Why:** a bar or symbol drawn by hand looks different from the others, and
escapes its labels differently.

**Checked by:** `lint-ruff`. **Not checked:** judgement.

### Render errors and output with photree's helpers

photree's helpers for
[general.md › Return data from the core, and render it in the external interface](https://github.com/iglootools/common/blob/main/guidelines/coding/general.md#return-data-from-the-core-and-render-it-in-the-external-interface)
and
[python.md › Print through Rich, escaping interpolated text exactly once](https://github.com/iglootools/common/blob/main/guidelines/coding/python.md#print-through-rich-escaping-interpolated-text-exactly-once):

- **Wording errors**: formatters in each package's `output.py`, or the CLI
  command.
- **Paths**, in a message or a suggested command: `common.fs.relative_path`.
- **Indentation**: `common.output.formatting.indent` (`INDENT` is the unit).
- **Escaping**: `common.output.formatting.markup_escape`. The progress bars
  (`clihelpers/progress.py`) escape the labels they are given, so callers pass
  plain text.

**Why:** every command then escapes, indents and prints paths the same way, and
no unescaped user text slips into Rich markup.

**Not checked:** judgement.

## Errors and Exit Codes

### Map each failure to the shared exit codes, and print its fix

Exit codes follow
[cli.md › Exit with 0, 1 or 2](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#exit-with-0-1-or-2).
In photree, 1 covers validation and check failures, missing metadata,
resolution errors and missing system tools; 2 covers an invalid config file.

An error prints the problem with `err_console.print()`, then the fix
(`"Run 'photree <command>' to <fix>."`), then raises `typer.Exit(code=1)`. A
usage error does both in one call, `raise usage_error("<problem>\n<fix>")`,
which exits 2.

**Why:** these are the cases a new command most often has to place.

**Not checked:** judgement.

### Declare and check system dependencies through `sysdeps`

photree's form of
[cli.md › Provide preflight checks and troubleshooting commands](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#provide-preflight-checks-and-troubleshooting-commands):
anything that shells out to `sips` or `exiftool` resolves its requirement
through `clihelpers/sysdeps.py` (`import_deps()`, `refresh_deps()`,
`EXIF_DEPS`, `FACE_DETECTION_DEPS`).

**Why:** a requirement written inline at the call site is missed when a new
binary is added.

**Checked by:** `lint-boundaries`. **Not checked:** judgement.

- Add the binary itself to `common/sysdeps.py`, never as a bare `shutil.which`.
- Keep the command/requirement table in
  [internals.md](../internals.md#system-dependencies) in sync.

Two call styles, matching what the command does:

- **Gate** — `require_system_deps(...)` prints the check lines and exits on a
  miss. The default.
- **Fold into a wider report** — the import family probes with
  `check_system_dependencies(...)` and passes the statuses into
  `run_preflight`, so a broken setup reports the missing binary *and* the
  staging/Image Capture problems in one pass. `import-check` is a pure
  diagnostic and depends on this.

Probing PATH is the CLI layer's job, as reading ambient state is under
[general.md › Pass the clock, the environment and configuration in](https://github.com/iglootools/common/blob/main/guidelines/coding/general.md#pass-the-clock-the-environment-and-configuration-in).
Library functions take the resolved statuses as a parameter. Which modules may
import `clihelpers`, and what renders the statuses instead, is in
[architecture.md › Layering](../architecture.md#layering).

## The CLI and the Domain

### Resolve the gallery in the CLI layer, and pass the value in

Finding the gallery (walking up to `.photree/gallery.yaml`) reads ambient state,
like probing PATH, so it is the CLI layer's job too. Core functions take the
resolved value, such as `link_mode: LinkMode` on `refresh_album_derived_data`
and `run_album_check`, and the CLI (or `albums/batchcli/`) calls
`foundation.gallery_metadata.resolve_link_mode`. A batch handler whose albums
may live in different galleries takes a resolver instead (`link_mode_for=...` on
`batch_refresh`, `batch_check` and the album batch import), still supplied by
the CLI.

**Why:** a core function that takes the value is tested with any link mode and
no gallery on disk, and runs unchanged when its albums come from several
galleries.

**Not checked:** judgement.

### Split a batch operation into command, wrapper and handler

photree's form of
[cli.md › Report progress from the core through callbacks](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#report-progress-from-the-core-through-callbacks-and-draw-it-in-the-cli),
in three layers:

1. **CLI command** (`albums/cli/*_cmd.py`, `gallery/cli/*_cmd.py`) — argument
   parsing, delegates to the shared wrapper
2. **Batch wrapper** (`albums/batchcli/<operation>.py`) — progress bars,
   output formatting, `typer.Exit`. Shared between `albums` and `gallery`
   commands
3. **Command handler** (`albums/cmd_handler/*.py`) — pure business logic with
   callbacks. A callback receives a record,
   never a label: `on_end(name, error)` gets the exception an album's step
   raised (or `None`), a check's `on_end` an `AlbumCheckEnd` with its problem
   kinds, and the wrapper words them (`on_step_end`, `on_check_end`). It
   stays in `albums/` because it is the domain of "a set of albums" (alongside
   `albums/index.py` and `albums/renamer.py`)

Which layer may import which is in
[architecture.md › Layering](../architecture.md#layering).

**Why:** the wrapper is shared by `albums` and `gallery`, so neither command
group imports the other.

**Checked by:** `lint-boundaries`. **Not checked:** judgement.

Album resolution helpers live in `albums/batchcli/resolution.py`:

- `resolve_check_batch_albums` — for check/list/refresh commands
- `resolve_batch_albums` — for archive-based commands (fix-ios)
- `resolve_init_batch_albums` — for init commands
- `resolve_gallery_albums` — for every `gallery` command that processes the
  gallery's albums: it scans `<gallery>/albums` only, through
  `discover_gallery_albums`, which the domain code also uses

### Gate gallery-wide changes on the light check, and run the full check on request

Two levels of album validation, used in different contexts:

- **Light check** (naming + cross-album collisions): fast, no media I/O.
  Used as a gate before `gallery refresh` and `gallery import`.
- **Full check** (structure, integrity, EXIF, cross-album): used by
  `check` commands. Supports `--no-checksum` and
  `--no-check-exif-date-match` to skip expensive operations.

**Why:** the light check is cheap enough to gate every gallery-wide change; the
full check reads every file, so it runs when asked.

**Not checked:** judgement.

See [internals.md — Checks](../internals.md#checks).
