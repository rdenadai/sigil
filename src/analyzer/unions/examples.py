"""Patterns that a message can suggest, because they compile where the reader would write them."""

from __future__ import annotations

import re
from collections.abc import Iterator

from src.analyzer.schema import SemanticError
from src.analyzer.symbols import ModuleSymbol, source_names
from src.analyzer.type_parts import subject_members
from src.analyzer.types import NONE, EnumType, SemanticType
from src.analyzer.unions.members import UnionMemberMixin
from src.lexer import Lexer
from src.parser import Parser
from src.parser.schema import ASTNode, ParserError

_NAME = re.compile(r"(?<![\w.])[A-Za-z_]\w*")


class PatternExampleMixin(UnionMemberMixin):
    """Write a pattern for one missing member, and keep it only when the analyzer accepts it."""

    def _arm_example(self, missing: SemanticType, coverage: dict, node: ASTNode, subject: SemanticType) -> str | None:
        """Return a pattern that covers the member, or None when only `_` can."""
        if missing == NONE:
            return "None"
        for text in self._example_texts(missing, coverage["labels"]):
            pattern = self._accepted_pattern(text, node, subject)
            if pattern is not None:
                covered = self._pattern_coverage(pattern, coverage["members"])[1]  # type: ignore[attr-defined]
                if missing in covered:
                    return text
        return None

    def _accepted_pattern(self, text: str, node: ASTNode, subject: SemanticType) -> ASTNode | None:
        """Return the pattern that the text gives, or None when an arm of the match cannot have it."""
        errors = len(self.diagnostics)
        try:
            lines = ["match value:", f"    {text} => 1"]
            arm = Parser(Lexer("<example>", lines).tokenize()).parse()["body"][0].children[0]
            # The analyzer keeps facts by the identity of a node, so the node must not be freed.
            node.metadata.setdefault("examples", []).append(arm)
            self._analyze_arm_pattern(arm, subject)  # type: ignore[attr-defined]
        except (SemanticError, ParserError, ExceptionGroup):
            return None
        finally:
            accepted = len(self.diagnostics) == errors
            del self.diagnostics[errors:]
        return arm.children[0] if accepted else None

    def _example_texts(self, missing: SemanticType, labels: dict) -> Iterator[str]:
        if missing not in labels:
            kinds = list(self._spellings(missing))
            hint = next(iter(_NAME.findall(source_names(str(missing)))), "v")[0].lower()
            yield from (f"{name}: {kind}" for name in (hint, "value") for kind in kinds)
            return
        name, record, enum = labels[missing]
        parts = []
        for field in record.fields.values():
            # The short form `{ n }` cannot tell the field `n` from a variant `n` of its type.
            shared = any(
                field.name in kind.symbol.variants
                for kind in subject_members(field.type) or (field.type,)
                if isinstance(kind, EnumType)
            )
            parts.append(f"{field.name}: _" if shared else field.name)
        fields = f" {{ {', '.join(parts)} }}" if parts else ""
        names = [*self._spellings(name), name.rpartition(".")[2]]
        yield from (written + fields for written in names)
        yield from (f"{written}{fields}: {kind}" for written in names for kind in self._spellings(enum))

    def _spellings(self, name: SemanticType | str) -> Iterator[str]:
        """The names of a type as its module declares them, then as an import of that module writes them."""
        text = source_names(str(name))
        yield text
        scope = self.current_scope
        while scope.enclosing_scope is not None:
            scope = scope.enclosing_scope
        for alias, module in scope.symbols.items():
            if isinstance(module, ModuleSymbol):
                yield _NAME.sub(lambda word: f"{alias}.{word[0]}" if word[0] in module.members else word[0], text)


__all__ = ["PatternExampleMixin"]
