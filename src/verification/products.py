"""Records and tuples: how they are made, and how their fields are read.

Such a value is one with a single case, so everything that a value with cases can do works for it too. It never changes,
so a copy is the value itself.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.symbols import source_names
from src.analyzer.types import BOOL, NONE, STRING, EnumType, OptionType, SemanticType, TupleType
from src.analyzer.unary_ternary import signed_integer_literal
from src.parser.schema import ASTNode, ASTType
from src.verification.program import RECEIVER, NotModelled, is_product
from src.verification.script import WIDTHS, Fields, Hidden, Ref, Seq, Sum, Term, boolean, constant, limits


class ProductsMixin:
    def _part(self: Any, node: ASTNode, kind: SemanticType) -> Term:
        """What goes into a field or a list."""
        if kind == NONE and node.type == ASTType.NONE_LITERAL:
            return Hidden(NONE, "none")
        return self._convert(node, self._modelled(kind, node))

    def _record(self: Any, node: ASTNode) -> Sum:
        """`Point { x: 1, ...other }` or `Shape.Rect { width: 1 }`."""
        kind = self._kind(node)
        variant = str(node.value).rpartition(".")[2] if isinstance(kind, EnumType) else ""
        if not isinstance(kind, EnumType) and not is_product(kind):
            raise NotModelled(self._name(node), node)
        index, kinds = next(
            (index, kinds) for index, (case, kinds) in enumerate(self.program.cases(kind)) if case == variant
        )
        given: dict[str, Term] = {}
        for child in node.children:  # In the order of the source, as the program does.
            if child.type == ASTType.SPREAD_EXPRESSION:
                spread = self._any(child.children[0])
                if spread.kind != kind or not is_product(kind):
                    raise NotModelled("a spread of another type", child)
                given |= zip(kinds, spread.fields[0], strict=True)
            else:
                given[str(child.value)] = self._contents(self._part(child.children[0], kinds[str(child.value)]))
        for name in kinds:
            if name not in given:
                given[name] = self._default(node, kind, name, kinds[name])
        return self._built(kind, index, tuple(given[name] for name in kinds))

    def _default(self: Any, node: ASTNode, kind: SemanticType, name: str, part: SemanticType) -> Term:
        """The value of a field that a literal leaves out: a number, a truth value, a string or `None`."""
        symbol = self.program.record(kind)
        fields = symbol.declaration.children if symbol is not None else []
        field = next((child for child in fields if child.value.name == name and child.children), None)
        default = field.children[0] if field is not None else node
        plain = part.wide or part
        number = signed_integer_literal(default)
        if default.type == ASTType.NONE_LITERAL and isinstance(plain, OptionType):
            return self._built(plain, 0, ())
        if default.type == ASTType.BOOLEAN_LITERAL and plain == BOOL:
            return boolean(str(default.value) == "true")
        if default.type == ASTType.STRING_LITERAL and plain == STRING:
            return self._literal(default)
        if number is None or plain not in WIDTHS or not limits(plain)[0] <= number <= limits(plain)[1]:
            raise NotModelled(f"the default of the field '{name}'", node)
        return constant(number, plain)

    def _unpacked(self: Any, node: ASTNode) -> Term:
        """What a pattern takes apart. The program never makes a tuple that is written there, which would copy lists."""
        if node.type != ASTType.TUPLE_LITERAL:
            return self._any(node)  # type: ignore[no-any-return]
        return self._tuple(node, shares=True)

    def _named(self: Any, names: dict[str, Term]) -> dict[str, Term]:
        """The values that a pattern names. A tuple among them is one that the program makes."""
        return {
            name: self._contents(value) if isinstance(value.kind, TupleType) else value for name, value in names.items()
        }

    def _tuple(self: Any, node: ASTNode, *, shares: bool = False) -> Sum:
        kind = self._kind(node)
        if not isinstance(kind, TupleType) or len(kind.elements) != len(node.children):
            raise NotModelled(self._name(node), node)
        parts = zip(node.children, kind.elements, strict=True)
        if not shares:
            return self._built(kind, 0, tuple(self._contents(self._part(child, part)) for child, part in parts))
        fields = [
            self._unpacked(child) if child.type == ASTType.TUPLE_LITERAL else self._part(child, part)
            for child, part in parts
        ]
        return self._built(kind, 0, tuple(fields))

    # Reading.

    def _member(self: Any, node: ASTNode) -> Term | None:
        """`point.x`, `line.first.x` or `value.method()`, where every step has the one after it as its child."""
        if RECEIVER in node.metadata:
            value = self._any(node.metadata[RECEIVER])
        else:
            cell = self._find(str(node.value))
            symbol = node.metadata.get("resolved_local_receiver") or node.metadata.get("receiver_symbol")
            value = (
                self._constant_text(node.metadata.get("resolved_receiver_symbol")) if cell is None else self.cells[cell]
            )
            if value is None:
                raise NotModelled(f"the variable '{source_names(str(node.value))}' of the module", node)
            kind = symbol.type.wide or symbol.type if symbol is not None else value.kind
            if kind != value.kind:
                value = self._narrowed(value, node, kind)
        member = node.children[0]
        while True:
            if member.type == ASTType.CALL_EXPRESSION:
                found = self._method(member, value, node)
            elif isinstance(value, Sum) and is_product(value.kind):
                names = list(self.program.cases(value.kind)[0][1])
                if str(member.value) not in names:
                    raise NotModelled(self._name(node), node)
                found = (value.fields[0] or ())[names.index(str(member.value))]
            else:
                raise NotModelled(self._name(node), node)
            if not member.children or member.type == ASTType.CALL_EXPRESSION:
                break
            value, member = found, member.children[0]
        if found is not None and found.kind != self._kind(node):
            raise NotModelled(self._name(node), node)
        return found

    def _method(self: Any, call: ASTNode, value: Term, node: ASTNode) -> Term | None:
        if isinstance(value, Ref | Seq):
            return self._list_method(call, value, node)
        if call.value == "len" and isinstance(value, Sum) and value.kind == STRING:
            return self._text_length(value)
        if call.value == "clone" and "provided_method" in call.metadata and not call.children:
            if isinstance(value, Sum) and is_product(value.kind) and self.program.runs_no_method(value.kind):
                return value
        raise NotModelled(f"the call of '{call.value}'", node)

    def _destructure(self: Any, node: ASTNode) -> None:
        """`let (a, b) = value` makes names, and `(a, b) := value` gives names of before a value."""
        source, pattern = node.children
        condition, names = self._pattern(pattern, self._unpacked(source))
        if condition != "true":
            raise NotModelled("destructuring that can fail", node)
        for name, value in self._named(names).items():
            if node.type == ASTType.DESTRUCTURING_DECLARATION:
                self._declare(name, value)
                continue
            cell = self._find(name)
            if cell is None or cell in self.kinds:
                raise NotModelled("an assignment to something other than a local variable", node)
            self.cells[cell] = self._widened(value, self.cells[cell].kind, node)

    def _tuple_pattern(self: Any, pattern: ASTNode, value: Term) -> tuple[str, dict[str, Term]]:
        if not isinstance(value, Sum) or not isinstance(value.kind, TupleType):
            raise NotModelled("this pattern", pattern)
        fields: Fields = value.fields[0] or ()
        parts = pattern.children
        if not parts or parts[-1].type != ASTType.REST_PATTERN:
            return self._case_pattern(value, 0, dict(enumerate(parts)))
        *firsts, rest = parts
        condition, names = self._case_pattern(value, 0, dict(enumerate(firsts)))
        if rest.value != "_":
            kind = TupleType(value.kind.elements[len(firsts) :])
            names[str(rest.value)] = self._built(kind, 0, fields[len(firsts) :])
        return condition, names


__all__ = ["ProductsMixin"]
