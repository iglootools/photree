# Python Conventions

Where photree's Python departs from the shared
[python.md](https://github.com/iglootools/common/blob/main/guidelines/coding/python.md).
Read it before changing any Python file, in `photree/`,
`tests/` or `tools/`.

<!-- toc -->
**On this page**

- [Exceptions](#exceptions)
  - [Defer an import inside the function that needs it, not with `lazy import`](#defer-an-import-inside-the-function-that-needs-it-not-with-lazy-import)
  - [Find the command's journal through a context variable](#find-the-commands-journal-through-a-context-variable)
<!-- tocstop -->

## Exceptions

### Defer an import inside the function that needs it, not with `lazy import`

Overrides
[python.md › Import at module level, and defer with `lazy import`](https://github.com/iglootools/common/blob/main/guidelines/coding/python.md#import-at-module-level-and-defer-with-lazy-import):
photree defers an import only to break an import cycle or to keep the face ML
stack (`insightface`, `onnxruntime`, `cv2`, `faiss`, `sklearn`, `scipy`, and
the `numpy` beneath them) out of CLI startup, by importing it inside the
function that uses it, or under `TYPE_CHECKING` for an annotation, with a
comment saying which case it is. An in-function import carries
`# noqa: PLC0415` with that reason on its line, and
`tests/unit/test_cli_startup_imports.py` fails if `import photree.cli` loads
any of the ML stack.

**Why:** `lazy import` needs Python 3.15, and photree is held on 3.14 because
onnxruntime publishes no cp315 wheels (the comment at `requires-python` in
`pyproject.toml`). Loading the ML stack at module level adds most of a second
to every CLI invocation.

**Retires when:** photree moves to Python 3.15, once onnxruntime publishes
cp315 wheels: these imports then become `lazy import`s.

### Find the command's journal through a context variable

Overrides
[general.md › Pass the clock, the environment and configuration in](https://github.com/iglootools/common/blob/main/guidelines/coding/general.md#pass-the-clock-the-environment-and-configuration-in),
which keeps ambient state out of the core: `photree/common/journal.py` holds the
journal of the command in progress in a `ContextVar`, which the functions of
`photree/common/filechanges.py` read. Nothing else in the core reads ambient
state.

**Why:** a journal passed as a parameter would go through every function between
a command and each of its writes, and one call that left it out would make a
change that cannot be undone, with nothing to show it. With no command in
progress, as in most tests, the functions only make the change.

**Never retires:** the number of functions in between does not shrink.
