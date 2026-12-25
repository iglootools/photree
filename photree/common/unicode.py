"""Compare text whatever Unicode form its accents are stored in."""

import unicodedata


def nfc(text: str) -> str:
    """
    Return *text* with each accent composed, for comparing it.

    An accented letter is one code point or a letter and a combining accent. The
    two look the same, and macOS finds a file under either, so names holding
    both are common in one gallery.
    """
    return unicodedata.normalize("NFC", text)
