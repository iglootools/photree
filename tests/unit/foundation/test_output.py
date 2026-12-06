from pathlib import Path

import pytest

from photree.foundation.metadata_io import InvalidMetadataError, MetadataErrorKind
from photree.foundation.output import format_metadata_problem


class TestFormatMetadataProblem:
    @pytest.mark.parametrize(
        "kind",
        [
            MetadataErrorKind.UNREADABLE,
            MetadataErrorKind.NOT_UTF8,
            MetadataErrorKind.NOT_YAML,
            MetadataErrorKind.INVALID_CONTENT,
            MetadataErrorKind.UNREADABLE_FACE_DATA,
        ],
    )
    def test_library_text_is_printed_as_it_is(self, kind: MetadataErrorKind) -> None:
        exc = InvalidMetadataError(
            Path("album.yaml"),
            kind,
            detail="line 3: [unclosed",
        )

        assert "line 3: [unclosed" in format_metadata_problem(exc)

    def test_not_mapping_names_the_type_found(self) -> None:
        exc = InvalidMetadataError(
            Path("album.yaml"),
            MetadataErrorKind.NOT_MAPPING,
            found="list",
        )

        assert "list" in format_metadata_problem(exc)
