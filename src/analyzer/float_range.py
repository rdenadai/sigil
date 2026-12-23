"""The value of a numeric literal as a floating type stores it."""

from __future__ import annotations

import struct
from math import inf, isfinite

from src.analyzer.types import FLOAT32, SemanticType


def float_value(lexeme: str) -> float:
    """Read a number as a float64; a number too large for one is infinite."""
    text = lexeme.replace("_", "")
    if not text.lstrip("+-").lower().startswith(("0x", "0o", "0b")):
        return float(text)
    try:
        return float(int(text, 0))
    except OverflowError:
        return inf


def fits_float(lexeme: str, kind: SemanticType) -> bool:
    """Tell whether a number stays finite when it is rounded to a floating type."""
    value = float_value(lexeme)
    try:
        struct.pack("f" if kind == FLOAT32 else "d", value)
    except OverflowError:
        return False
    return isfinite(value)
