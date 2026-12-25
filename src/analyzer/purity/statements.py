"""What the statements that choose, repeat, return or perform add to the facts of a body."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from src.analyzer.purity.cells import ELEMENT, Cell, join
from src.analyzer.purity.facts import BLOCKING, EFFECT
from src.analyzer.types import MapType, OptionType, ResultType
from src.parser.schema import ASTNode, ASTType


class StatementScannerMixin:
    home: Any
    frame: Any
    handled: list[dict[str, set[str]]]
    handles: list[Cell]
    caught: list[Cell]

    def _conditional_statement(self: Any, node: ASTNode) -> None:
        for arm in node.children:
            if isinstance(arm.value, ASTNode):
                self.expression(arm.value)
            self.block(arm.children)

    def _assert_statement(self: Any, node: ASTNode) -> None:
        function = node.metadata.get("clause_function")
        if function is None:
            for child in node.children:
                self.expression(child)
        else:
            # A clause of a loop is a pure function of the names around it.
            self.function_frame(function, node.children, None, node)

    def _loop_statement(self: Any, node: ASTNode) -> None:
        around = self.repeat()
        if isinstance(node.value, ASTNode):
            self.expression(node.value)
        self.block(node.children)
        self.step, self.repeats = around

    def repeat(self: Any) -> tuple[object, bool]:
        """Start code that can run more than once, and return what to restore after it."""
        around = self.step, self.repeats
        self.step, self.repeats = object(), True
        return around

    def _for_statement(self: Any, node: ASTNode) -> None:
        count = len(node.value)
        source = node.children[count]
        value = self.expression(source)
        self.consume(value, source, source)
        is_map = isinstance(self.type_of(source), MapType) and "generator_cursor" not in node.metadata
        element = value and value.field(ELEMENT) if is_map else self.element(value, self.type_of(source))
        names = {str(target.value): element for target in node.value}
        if count == 2 and not is_map:
            names[str(node.value[0].value)] = None
        around = self.repeat()
        self.block(node.children[count + 1 :], names)
        self.step, self.repeats = around

    def _try_statement(self: Any, node: ASTNode) -> None:
        self.caught.append(Cell())
        self.block(node.value)
        error = self.caught.pop()
        for clause in node.children:
            names: dict[str, Cell | None] = {}
            self.bind_pattern(clause.value, error, names.__setitem__)
            self.block(clause.children, names)

    def _try_expression(self: Any, node: ASTNode) -> Cell | None:
        """`value?` gives the value, or leaves the function or the `try` with the error."""
        value = self.expression(node.children[0])
        kind = self.type_of(node.children[0])
        if isinstance(kind, ResultType) and not self.can_change(kind.error) or isinstance(kind, OptionType):
            return value  # Nothing can change the error, and nothing else leaves.
        if self.caught:
            join(self.caught[-1], value)
        else:
            self.give(value)
        return value

    def give(self: Any, value: Cell | None) -> None:
        """Add a value that the function can return."""
        if value is not None:
            self.frame.returns.append(value)

    def _return_statement(self: Any, node: ASTNode) -> None:
        for child in node.children:
            self.give(self.expression(child))

    def _yield_statement(self: Any, node: ASTNode) -> None:
        self.frame.yielded = self.frame.yielded or Cell()
        for child in node.children:
            value = self.expression(child)
            if node.type == ASTType.YIELD_FROM_STATEMENT and value is not None:
                self.consume(value, child, child)
                value = value.field(ELEMENT)
            join(self.frame.yielded.field(ELEMENT), value)

    _yield_from_statement = _yield_statement

    def _match_statement(self: Any, node: ASTNode) -> Cell | None:
        subject = self.expression(node.value)
        result = None
        for arm in node.children:
            names: dict[str, Cell | None] = {}
            self.bind_pattern(arm.children[0], subject, names.__setitem__)
            result = join(result, self.block(arm.children[1:], names))
        return result

    _match_expression = _match_statement

    def _unsafe_block(self: Any, node: ASTNode) -> None:
        for child in node.children:
            self.statement(child)

    def _handle_expression(self: Any, node: ASTNode) -> Cell | None:
        clauses = node.children[1:]
        handler: dict[str, set[str]] = {}
        for clause in clauses:
            handler.setdefault(self.home._effect_name(clause.value[0]), set()).add(clause.value[1])
        self.handled.append(handler)
        # A clause runs in the middle of the computation.
        around = self.repeat()
        result = Cell()
        join(result, self.expression(node.children[0]))
        self.handled.pop()
        self.handles.append(result)
        for clause in clauses:
            names: dict[str, Cell | None] = {name: self.unknown() for name in clause.value[2]}
            outer, self.frame.returns = self.frame.returns, []
            self.give(self.block(clause.children, names))
            for value in self.frame.returns:
                join(result, value)
            self.frame.returns = outer
        self.handles.pop()
        self.step, self.repeats = around
        return result.find()

    def _abort_expression(self: Any, node: ASTNode) -> None:
        for child in node.children:
            value = self.expression(child)
            if self.handles:
                join(self.handles[-1], value)
            else:
                self.give(value)

    def _resume_expression(self: Any, node: ASTNode) -> Cell | None:
        values = [self.expression(child) for child in node.children]
        self.leak(values, node, "gives it to the code that performed the effect, which can change it")
        return self.handles[-1] if self.handles else self.unknown()

    def _perform_expression(self: Any, node: ASTNode) -> Cell | None:
        effect, operation = node.value
        effect = node.metadata.get("resolved_effect", effect)
        if not any(operation in handler.get(effect, ()) for handler in self.handled):
            self.add((EFFECT, effect), node, f"performs '{effect}.{operation}'")
        values = [self.expression(child) for child in node.children]
        self.leak(values, node, f"gives it to the handler of '{effect}.{operation}', which can change it")
        return self.unknown() if self.can_change(self.type_of(node)) else None

    def performs(self: Any, effects: Iterable[str], node: ASTNode, name: str) -> None:
        """Add the effects of a callee that no handler around the call takes."""
        for effect in sorted(effects):
            effect = self.home._effect_name(effect)
            operations = set(self.home._effect_operations.get(effect, ()))
            covered = {operation for handler in self.handled for operation in handler.get(effect, ())}
            if effect != BLOCKING and (not operations or operations != covered):
                self.add((EFFECT, effect), node, f"{self.calls(name)}, which has the effect '{effect}'")


__all__ = ["StatementScannerMixin"]
