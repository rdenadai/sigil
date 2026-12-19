"""The Sigil formatter: canonical indentation, spacing, blank lines and comments, checked against the tokens."""

from src.formatter.layout import FormatError, format_source

__all__ = ["FormatError", "format_source"]
