from pathlib import Path

from photree.clihelpers.resolution import format_invalid_metadata
from photree.foundation.metadata_io import InvalidMetadataError, MetadataErrorKind


class TestFormatInvalidMetadata:
    def test_derived_file_says_it_can_be_rebuilt(self) -> None:
        exc = InvalidMetadataError(
            Path("/g/album/.photree/cache/exif/main.yaml"),
            MetadataErrorKind.NOT_YAML,
            detail="mapping values are not allowed here",
            derived=True,
        )

        message = format_invalid_metadata(exc, Path("/g"))

        assert "album/.photree/cache/exif/main.yaml" in message
        assert (
            """'photree album refresh --album-dir "album" --refresh-exif-cache'"""
            in message
        )
        assert (
            """'photree album refresh --album-dir "album" --redetect-faces'"""
            in message
        )
        assert "does not regenerate" not in message

    def test_source_file_says_to_restore_it(self) -> None:
        exc = InvalidMetadataError(
            Path("/g/album/.photree/album.yaml"),
            MetadataErrorKind.NOT_MAPPING,
            found="NoneType",
        )

        message = format_invalid_metadata(exc, Path("/g"))

        assert "Restore the file from a backup" in message
