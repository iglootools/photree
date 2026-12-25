"""
Metadata errors and YAML I/O.

Every ``.photree/*.yaml`` store distinguishes *absent* (``None``: nothing
has been written yet) from *present but unreadable* (an error). Folding the
two together is how a truncated ``album.yaml`` used to make ``album init``
mint a fresh ID and silently orphan every collection reference to the old
one.
"""

from collections.abc import Callable
from contextlib import nullcontext
from enum import StrEnum
from pathlib import Path
from typing import cast

import yaml
from pydantic import BaseModel, ValidationError

from photree.common.filechanges import derived_change, replacing
from photree.common.kebab import kebab
from photree.common.replacement import replaced_file

# libyaml's safe loader and dumper when PyYAML was built with it (its
# wheels are): as safe as the pure-Python ones, about eight times faster on
# the media-ids and EXIF cache files gallery-wide passes read for every album.
_SAFE_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_SAFE_DUMPER = getattr(yaml, "CSafeDumper", yaml.SafeDumper)


class MetadataErrorKind(StrEnum):
    """Why a metadata file that exists cannot be used."""

    UNREADABLE = "unreadable"  # the OS refused to read it: *detail* is its message
    NOT_UTF8 = "not-utf8"  # *detail* is the decoder's message
    NOT_YAML = "not-yaml"  # *detail* is the YAML parser's message
    NOT_MAPPING = "not-mapping"  # parsed, but to *found*, not a mapping
    INVALID_CONTENT = "invalid-content"  # *detail* is pydantic's validation report
    MISSING = "missing"  # resolution found it, the read did not
    DISAPPEARED = "disappeared"  # listed, then gone before it was read
    UNREADABLE_FACE_DATA = "unreadable-face-data"  # *detail* is numpy's or zip's
    LEGACY_FACE_DATA = "legacy-face-data"  # written in a format no longer read


class InvalidMetadataError(ValueError):
    """
    A metadata file exists but its content cannot be used.

    Carries the path and the *kind* of problem as structured data, so the CLI
    words it and renders the path with ``relative_path``, and tests assert on
    fields, not prose. *detail* is the text of the library that refused the
    file (the YAML parser, pydantic, the OS), kept as it is for the CLI to
    print; *found* is the YAML type a ``NOT_MAPPING`` file holds instead.
    *derived* marks a cache photree rebuilds from the album's files, which
    the user can delete, unlike a file holding IDs nothing else records.
    """

    def __init__(
        self,
        path: Path,
        kind: MetadataErrorKind,
        *,
        detail: str | None = None,
        found: str | None = None,
        derived: bool = False,
    ) -> None:
        """Build the error from the file's path, the kind of problem and its fields."""
        self.path = path
        self.kind = kind
        self.detail = detail
        self.found = found
        self.derived = derived
        super().__init__(
            f"Invalid metadata in {path}: {kebab(kind)}"
            + (f" ({detail})" if detail is not None else ""),
        )

    def as_derived(self) -> InvalidMetadataError:
        """Return the same error, marked as one about a derived cache."""
        return InvalidMetadataError(
            self.path,
            self.kind,
            detail=self.detail,
            found=self.found,
            derived=True,
        )


def load_yaml_mapping(path: Path) -> dict[str, object] | None:
    """
    Read a YAML mapping, or ``None`` if *path* does not exist.

    Raises :class:`InvalidMetadataError` when the file exists but cannot be
    read (no permission, an I/O error), is not UTF-8, is not parseable YAML
    or does not hold a mapping (empty and truncated files included), so the
    gallery-wide scans that report a bad file per item catch it too.
    """
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
        # ruff cannot tell that _SAFE_LOADER is a safe loader.
        raw = yaml.load(text, Loader=_SAFE_LOADER)  # noqa: S506
    except OSError as exc:
        raise InvalidMetadataError(
            path,
            MetadataErrorKind.UNREADABLE,
            detail=exc.strerror or type(exc).__name__,
        ) from exc
    except UnicodeDecodeError as exc:
        raise InvalidMetadataError(
            path,
            MetadataErrorKind.NOT_UTF8,
            detail=str(exc),
        ) from exc
    except yaml.YAMLError as exc:
        raise InvalidMetadataError(
            path,
            MetadataErrorKind.NOT_YAML,
            detail=str(exc),
        ) from exc
    if not isinstance(raw, dict):
        raise InvalidMetadataError(
            path,
            MetadataErrorKind.NOT_MAPPING,
            found=type(raw).__name__,
        )
    # isinstance cannot check the keys' type; the models callers validate *raw* against
    # do.
    return cast("dict[str, object]", raw)


def validate_metadata[M: BaseModel](path: Path, model_cls: type[M], raw: object) -> M:
    """Validate *raw* against *model_cls*, reporting failures against *path*."""
    try:
        return model_cls.model_validate(raw)
    except ValidationError as exc:
        raise InvalidMetadataError(
            path,
            MetadataErrorKind.INVALID_CONTENT,
            detail=str(exc),
        ) from exc


def write_yaml(path: Path, data: object, *, derived: bool = False) -> None:
    """
    Write *data* as block-style YAML in UTF-8, preserving key order.

    The content goes to a temporary file beside *path*, is flushed to disk,
    then renamed over *path*, so a reader sees either the old file or the new
    one whole. Writing in place truncates first: a kill, crash or full disk
    mid-write left an empty or partial ``album.yaml``, and with it the album's
    only copy of its ID. A temporary file a crash leaves behind is overwritten
    by the next write.

    The command in progress keeps the old file to undo the write, unless it is
    *derived*, which a refresh rebuilds.
    """
    text = yaml.dump(
        data,
        Dumper=_SAFE_DUMPER,
        default_flow_style=False,
        sort_keys=False,
    )
    if derived:
        derived_change(path)
    with nullcontext() if derived else replacing(path), replaced_file(path) as f:
        f.write(text.encode())


def read_or_none[T](load: Callable[[Path], T | None], directory: Path) -> T | None:
    """
    Load *directory*'s metadata, mapping unreadable content to ``None``.

    Only for gallery-wide scans whose callers turn ``None`` into a per-item
    error (never into "absent, create a fresh one"): one corrupt file is then
    reported alongside every other problem instead of aborting the scan on the
    first.
    """
    try:
        return load(directory)
    except ValueError:
        # InvalidMetadataError, and pydantic's ValidationError raised by
        # loaders that predate it, are both ValueErrors.
        return None
