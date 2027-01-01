# Image Engines

What an image engine must respect, and what adding one must update. Read it
before adding one, before changing what an existing one runs, and before
converting or reading an image anywhere. How the existing ones work is in
[internals.md › Image Engines](../internals.md#image-engines).

<!-- toc -->
**On this page**

- [Rules](#rules)
  - [Convert and read images through the image engine](#convert-and-read-images-through-the-image-engine)
  - [Import the libraries of an engine where they are used](#import-the-libraries-of-an-engine-where-they-are-used)
  - [Tell a damaged image from an unsupported one](#tell-a-damaged-image-from-an-unsupported-one)
  - [Put in the identity all that decides what the engine reads](#put-in-the-identity-all-that-decides-what-the-engine-reads)
- [Adding an engine](#adding-an-engine)
<!-- tocstop -->

## Rules

### Convert and read images through the image engine

No code outside `photree/imageengine/` runs `sips`, or imports Pillow,
pillow-heif or rawpy. Nor does it ask which system it runs on to convert an
image: it asks the engine. Reading a thumbnail with OpenCV is the one exception,
since the engine made it a JPEG.

**Why:** the libraries are not installed on a Mac, so an import elsewhere works
in CI and fails for the users. And an engine can then be changed by reading one
file.

**Not checked:** judgement.

### Import the libraries of an engine where they are used

Import them inside the functions of the engine, with
`# noqa: PLC0415 - see the module's docstring`.

**Why:** both engines are imported on every system, and the libraries are only
on some. They also take longer to load than most commands to run.

**Checked by:** `test unit`, which fails when starting the CLI loads one of
them.

### Tell a damaged image from an unsupported one

Raise `UnsupportedImageError` only when nothing is known to be wrong with the
image, and `ImageEngineError` otherwise. Wrap the errors of a library that are
not an `OSError`.

**Why:** a refresh succeeds in spite of an unsupported image, and does not try
it again with the same engine. A damaged photo reported that way would be lost
without anybody knowing. An error that is not an `OSError` stops the whole
refresh.

**Checked by:** `test unit`, for an image that is none. **Not checked:**
judgement.

### Put in the identity all that decides what the engine reads

`identity` names the engine and the version of each of its libraries.

**Why:** the unsupported images are tried again when it changes. A library whose
version is left out would be upgraded, and its new formats never tried.

**Not checked:** judgement.

## Adding an engine

| What | Where |
|---|---|
| The engine | a module in `photree/imageengine/` |
| Which systems use it | `photree/imageengine/engines.py` |
| The programs it runs, if any | `photree/common/sysdeps.py`, with their purpose and how to install them |
| The libraries it imports, if any | `dependencies` in `pyproject.toml`, under the marker of its systems, and the `dev` group without a marker |
| Their licenses | [installation.md](../installation.md#licenses-of-the-linux-image-libraries), when one asks something of the users |
| The tests all engines pass | `ENGINES` in `tests/unit/imageengine/test_engines.py`, marked with [what the engine needs](../test-runtimes.md#what-a-test-needs) |
| What is particular to it | a test module of its own, beside it |
| A system no workflow runs on | a weekly workflow, listed in [continuous-integration.md](../continuous-integration.md#workflows) |
| What it converts, and what it loses | the table in [features.md](../features.md#image-conversion) |
| How it works, and every command it runs | [internals.md](../internals.md#image-engines) |

**Why:** a test skipped because its engine is missing passes on the very system
where the engine is broken.

**Checked by:** `test unit`, for the engine added to `ENGINES`. **Not checked:**
judgement.
