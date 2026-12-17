"""Base58 encoding and decoding (Bitcoin alphabet)."""

import functools

BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def base58_encode(data: bytes) -> str:
    """Encode *data* as a base58 string (Bitcoin alphabet)."""
    n = int.from_bytes(data, "big")
    # Documented exception (docs/guidelines/README.md): loop-carried state — each
    # digit is the remainder of the quotient the previous step left.
    result: list[str] = []
    while n > 0:
        n, remainder = divmod(n, 58)
        result.append(BASE58_ALPHABET[remainder])
    leading_zeros = len(data) - len(data.lstrip(b"\x00"))
    return BASE58_ALPHABET[0] * leading_zeros + "".join(reversed(result))


def _push_digit(n: int, digit: str) -> int:
    """Return *n* with the base58 *digit* appended as its lowest digit."""
    return n * 58 + BASE58_ALPHABET.index(digit)


def base58_decode(s: str) -> bytes:
    """
    Decode the base58 string *s* (Bitcoin alphabet) to bytes.

    Raises :class:`ValueError` when *s* holds a character outside the alphabet.
    """
    n = functools.reduce(_push_digit, s, 0)
    leading_ones = len(s) - len(s.lstrip(BASE58_ALPHABET[0]))
    byte_length = max((n.bit_length() + 7) // 8, 1) if n else 0
    return b"\x00" * leading_ones + (n.to_bytes(byte_length, "big") if n else b"")
