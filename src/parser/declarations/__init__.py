"""Parser support for class, protocol, record, and C extern declarations."""

from src.parser.declarations.externs import ExternParserMixin
from src.parser.declarations.statements import DeclarationStatementParserMixin

__all__ = ["DeclarationStatementParserMixin", "ExternParserMixin"]
