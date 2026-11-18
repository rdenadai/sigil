"""Public ``Parser`` facade.

Composes ``ExpressionParserMixin``, ``StatementParserMixin``, and
``ParserBase`` into a single class. Re-exports the parser constants
that older code imports from this module.
"""

from src.parser.base import ParserBase
from src.parser.constants import (
    COLLECTION_ANNOTATIONS,
    COMPARISON_OPERATORS,
    COMPOUND_ASSIGNMENT_OPERATORS,
    TERM_OPERATORS,
    TOKEN_INDENTATION_TYPES,
    TYPE_ANNOTATIONS,
    TYPE_DEFAULT_FACTORIES,
    TYPE_PARSE,
)
from src.parser.decorators import DecoratorParserMixin
from src.parser.destructuring import DestructuringParserMixin
from src.parser.expressions import ExpressionParserMixin
from src.parser.effects import EffectsParserMixin
from src.parser.generics import GenericParserMixin
from src.parser.junctions import JunctionParserMixin
from src.parser.statements import StatementParserMixin


class Parser(
    DestructuringParserMixin,
    GenericParserMixin,
    JunctionParserMixin,
    ExpressionParserMixin,
    DecoratorParserMixin,
    StatementParserMixin,
    EffectsParserMixin,
    ParserBase,
):
    """Recursive-descent parser for Sigil.

    Cursor and recovery live in ``ParserBase``; the grammar is split
    between ``ExpressionParserMixin`` (literals, operators, pipes, and
    the ``try`` operator), ``GenericParserMixin`` (generic types), and
    ``StatementParserMixin``
    (declarations, control flow, classes, match patterns, and the
    top-level statement dispatch).
    """


__all__ = [
    "COLLECTION_ANNOTATIONS",
    "COMPARISON_OPERATORS",
    "COMPOUND_ASSIGNMENT_OPERATORS",
    "Parser",
    "TERM_OPERATORS",
    "TOKEN_INDENTATION_TYPES",
    "TYPE_ANNOTATIONS",
    "TYPE_DEFAULT_FACTORIES",
    "TYPE_PARSE",
]
