"""Conditions, loops, and the ways out of a block."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.comptime import merged_integer
from src.analyzer.contracts.loops import CHECKS, EARLY_CHECKS
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import VariableSymbol
from src.analyzer.types import (
    BOOL,
    CHAR,
    INT64,
    NONE,
    STRING,
    ArrayType,
    CollectionType,
    EntryType,
    IteratorType,
    JunctionType,
    MapType,
    RangeType,
    ResultType,
    SemanticType,
    TupleType,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType


class FlowAnalyzerMixin(AnalyzerBase):
    """Checks the statements that choose which code runs next."""

    @staticmethod
    def _can_break(node: ASTNode) -> bool:
        """Tell whether a `loop:` ends by a break. One that an error left unvisited must not cause a second error."""
        return node.metadata.get("loop_can_break", False)

    def _block_guarantees_return(self, nodes: list[ASTNode]) -> bool:
        return any(self._statement_guarantees_return(node) for node in nodes)

    def _statement_guarantees_return(self, node: ASTNode) -> bool:
        if node.type in {ASTType.RETURN_STATEMENT, ASTType.ABORT_EXPRESSION}:
            return True
        if node.type == ASTType.TRY_STATEMENT:
            catches = [child for child in node.children if child.type == ASTType.CATCH_CLAUSE]
            protected_returns = self._block_guarantees_return(node.value)
            if not catches:
                return protected_returns
            return protected_returns and all(self._block_guarantees_return(catch.children) for catch in catches)
        if node.type == ASTType.MATCH_STATEMENT:
            arms = node.children
            return bool(
                arms
                and len(arms[-1].children) == 2
                and self._is_irrefutable_pattern(arms[-1].children[0])
                and all(self._statement_guarantees_return(arm.children[-1]) for arm in arms)
            )
        if node.type != ASTType.CONDITIONAL_STATEMENT:
            if node.type == ASTType.LOOP_STATEMENT and node.value is None:
                return not self._can_break(node)
            return False
        branches = node.children
        if not branches or branches[-1].type != ASTType.ELSE_STATEMENT:
            return False
        return all(self._block_guarantees_return(branch.children) for branch in branches)

    def _loop_body_exits(self, statements: list[ASTNode]) -> set[str | None]:
        """Collect reachable exits from a block; None means the next statement can run."""
        exits: set[str | None] = {None}
        for statement in statements:
            if None not in exits:
                break
            exits.remove(None)
            exits.update(self._loop_statement_exits(statement))
        return exits

    def _loop_statement_exits(self, node: ASTNode) -> set[str | None]:
        if node.type in {
            ASTType.BREAK_STATEMENT,
            ASTType.CONTINUE_STATEMENT,
            ASTType.RETURN_STATEMENT,
            ASTType.ABORT_EXPRESSION,
        }:
            return {node.type}
        if node.type == ASTType.CONDITIONAL_STATEMENT:
            exits: set[str | None] = set()
            for branch in node.children:
                condition = branch.value
                if condition is not None and condition.type == ASTType.BOOLEAN_LITERAL:
                    if str(condition.value).lower() == "false":
                        continue
                exits.update(self._loop_body_exits(branch.children))
                if branch.type == ASTType.ELSE_STATEMENT or (
                    condition is not None and condition.type == ASTType.BOOLEAN_LITERAL
                ):
                    return exits
            return exits | {None}
        if node.type == ASTType.TRY_STATEMENT:
            exits = self._loop_body_exits(node.value)
            for clause in node.children:
                clause_exits = self._loop_body_exits(clause.children)
                if clause.type == ASTType.FINALLY_CLAUSE:
                    if None not in clause_exits:
                        return clause_exits
                    clause_exits.remove(None)
                exits.update(clause_exits)
            return exits
        if node.type == ASTType.MATCH_STATEMENT:
            return set().union(*(self._loop_statement_exits(arm.children[-1]) for arm in node.children))
        if node.type == ASTType.LOOP_STATEMENT and node.value is None and not self._can_break(node):
            return set()
        # A break in a nested loop belongs to that loop.
        return {None}

    def _visit_ConditionalStatement(self, node: ASTNode) -> None:
        """Analyze conditional branches and constructor field initialization."""
        in_constructor = self._constructor_initialized_fields is not None
        if in_constructor:
            initial = set(self._constructor_initialized_fields or set())
            assigned_initial = set(self._constructor_assigned_fields or set())
            explicit_initial = set(self._constructor_explicit_fields or set())
            aliases_initial = dict(self._receiver_aliases)
            aliases = dict(aliases_initial)
            branch_states = []
            assigned_states = []
            explicit_states = []
        conditions = [branch.value for branch in node.children if branch.type != ASTType.ELSE_STATEMENT]
        symbols = self._written_constant_symbols([*node.children, *conditions])  # type: ignore[attr-defined]
        remaining_values = [symbol.compile_time_integer for symbol in symbols]
        outcomes = []
        remaining = True
        for branch in node.children:
            if in_constructor:
                self._constructor_initialized_fields = set(initial)
                self._constructor_assigned_fields = set(assigned_initial)
                self._constructor_explicit_fields = set(explicit_initial)
                self._receiver_aliases = dict(aliases_initial)
            for symbol, value in zip(symbols, remaining_values, strict=True):
                self._set_compile_time_integer(symbol, value)
            condition = branch.value if branch.type != ASTType.ELSE_STATEMENT else None
            if condition is not None:
                checked = self._safe_visit(condition)
                condition_type = self._node_type(checked)
                if not isinstance(condition_type, UnknownType) and not (
                    condition_type == BOOL or self._junction_contains_only_bools(condition_type)  # type: ignore[attr-defined]
                ):
                    self._raise_error("If condition requires bool", branch, TypeMismatchError, code="E0300")
            after_condition = [symbol.compile_time_integer for symbol in symbols]
            self._visit_scoped_children(branch.children)
            if in_constructor:
                branch_states.append(set(self._constructor_initialized_fields or set()))
                assigned_states.append(set(self._constructor_assigned_fields or set()))
                explicit_states.append(set(self._constructor_explicit_fields or set()))
                aliases |= self._receiver_aliases
            literal = (
                str(condition.value).lower()
                if condition is not None and condition.type == ASTType.BOOLEAN_LITERAL
                else None
            )
            if remaining and literal != "false" and not self._block_guarantees_return(branch.children):
                outcomes.append([symbol.compile_time_integer for symbol in symbols])
            if remaining:
                remaining_values = after_condition
            if branch.type == ASTType.ELSE_STATEMENT or literal == "true":
                remaining = False
        if remaining:
            outcomes.append(remaining_values)
        if in_constructor:
            self._receiver_aliases = aliases
            if not any(branch.type == ASTType.ELSE_STATEMENT for branch in node.children):
                branch_states.append(initial)
                assigned_states.append(assigned_initial)
                explicit_states.append(explicit_initial)
            self._constructor_initialized_fields = set.intersection(*branch_states) if branch_states else initial
            self._constructor_assigned_fields = (
                set.intersection(*assigned_states) if assigned_states else assigned_initial
            )
            self._constructor_explicit_fields = (
                set.intersection(*explicit_states) if explicit_states else explicit_initial
            )
        for index, symbol in enumerate(symbols):
            values = [outcome[index] for outcome in outcomes]
            self._set_compile_time_integer(symbol, merged_integer(*values))

    def _visit_IfStatement(self, node: ASTNode) -> None:
        condition = self._safe_visit(node.value)
        if not isinstance(self._node_type(condition), UnknownType) and self._node_type(condition) != BOOL:
            self._raise_error("If condition requires bool", node, TypeMismatchError, code="E0300")
        self._visit_scoped_children(node.children)

    _visit_ElseIfStatement = _visit_IfStatement

    def _visit_ElseStatement(self, node: ASTNode) -> None:
        self._visit_scoped_children(node.children)

    def _visit_scoped_children(self, children: list[ASTNode]) -> None:
        previous_scope = self.current_scope
        self._enter_scope()
        for child in children:
            self._safe_visit(child)
        self._leave_scope(previous_scope)

    def _visit_LoopStatement(self, node: ASTNode) -> None:
        self._track_loop_receiver_aliases(node.children)
        if node.value is not None:
            condition = self._safe_visit(node.value)
            if not isinstance(self._node_type(condition), UnknownType) and not (
                self._node_type(condition) == BOOL or self._junction_contains_only_bools(self._node_type(condition))  # type: ignore[attr-defined]
            ):
                self._raise_error("Loop condition requires bool", node, TypeMismatchError, code="E0300")
            if node.value.type == ASTType.BOOLEAN_LITERAL and str(node.value.value).lower() == "true":
                node.value = None  # `loop true:` is `loop:`, also for the code after it.
        symbols = self._written_constant_symbols(  # type: ignore[attr-defined]
            [*node.children, *([node.value] if node.value is not None else [])]
        )
        before = [symbol.compile_time_integer for symbol in symbols]
        never_runs = (
            node.value is not None
            and node.value.type == ASTType.BOOLEAN_LITERAL
            and str(node.value.value).lower() == "false"
        )
        if not never_runs:
            for symbol in symbols:
                self._set_compile_time_integer(symbol, None)
        for check in node.metadata.get(EARLY_CHECKS, ()):
            self._safe_visit(check)
        self._loop_depth += 1
        try:
            self._visit_scoped_children(node.children)
            if node.value is None:
                node.metadata["loop_can_break"] = ASTType.BREAK_STATEMENT in self._loop_body_exits(node.children)
        finally:
            self._loop_depth -= 1
            for index, symbol in enumerate(symbols):
                self._set_compile_time_integer(symbol, before[index] if never_runs else None)

    def _require_pipeline_result(self, node: ASTNode, what: str) -> None:
        """Check that the function can return the error of an iterator."""
        return_type = self._function_return_types[-1] if self._function_return_types else NONE
        error = self._pipeline_error()  # type: ignore[attr-defined]
        if not isinstance(return_type, ResultType) or not self._takes_error(return_type.error, error, node):  # type: ignore[attr-defined]
            self._raise_error(
                f"{what} a return type Result[..., PipelineError] or Result[..., Error]",
                node,
                TypeMismatchError,
                code="E0369",
            )

    def _visit_ForStatement(self, node: ASTNode) -> None:
        iterators = node.value if isinstance(node.value, list) else []
        iterable_index = len(iterators)
        self._track_loop_receiver_aliases(node.children[iterable_index + 1 :])
        iterable = node.children[iterable_index]
        source = self._safe_visit(iterable)
        iterable_node = self._iterated(source, "Value is not iterable", "E0300")  # type: ignore[attr-defined]
        node.children[iterable_index] = iterable = iterable_node
        iterable_type = self._node_type(iterable_node)
        if len(iterators) == 2 and iterators[0].value == iterators[1].value != "_":
            self._raise_error(f"Loop name '{iterators[1].value}' is bound more than once", iterators[1], code="E0360")
        if isinstance(iterable_type, MapType):
            if len(iterators) == 2 and iterators[1].value == "_":  # nothing reads the value
                node.children[1:2] = []
                iterators = node.value = iterators[:1]
            if self._consumer_runs_in_loop(node):  # type: ignore[attr-defined]
                node.metadata["generator_cursor"] = True
                iterators = self._take_entry_apart(node)
        elif len(iterators) == 2 and iterable_node is not source and isinstance(iterable_type, IteratorType):
            # A map of a class, whose `iter` gives entries, has a key and a value for two names as a map has.
            if isinstance(iterable_type.element, EntryType):
                iterators = self._take_entry_apart(node)
        iterable_index = len(iterators)
        bindings: tuple[SemanticType, ...]
        if isinstance(iterable_type, IteratorType):
            if self._in_finally:
                self._raise_error(
                    "Iterator loops are not allowed inside finally", node, TypeMismatchError, code="E0371"
                )
            self._require_pipeline_result(node, "Iterator loops require")
        if isinstance(iterable_type, RangeType):
            bindings = (iterable_type.element,)
        elif isinstance(iterable_type, IteratorType):
            bindings = (INT64, iterable_type.element) if len(iterators) == 2 else (iterable_type.element,)
        elif isinstance(iterable_type, JunctionType):
            if len(iterators) != 1:
                self._raise_error("Junction iteration requires one binding", node, TypeMismatchError, code="E0376")
            bindings = (self._value_type(iterable_node),)
        elif isinstance(iterable_type, MapType):
            key, value = iterable_type.key, iterable_type.value
            bindings = (EntryType(key, value),) if "generator_cursor" in node.metadata else (key, value)
        elif isinstance(iterable_type, TupleType) and not iterable_type.variadic:
            self._raise_error(
                f"A loop needs a tuple[T, ...], got {iterable_type}",
                iterable,
                TypeMismatchError,
                code="E0300",
                note="The elements of a fixed tuple are positions, which may have different types",
                help="Take them apart with `let (first, second) = ...`, or use a list",
            )
        elif isinstance(iterable_type, TupleType):
            # A variadic tuple is a frozen list at run time, so its loop is a list loop.
            element = iterable_type.elements[0]
            self._wrap_conversion(iterable, iterable_type)  # type: ignore[attr-defined]
            self._record_copied_type(iterable, CollectionType("list", element))
            bindings = (INT64, element) if len(iterators) == 2 else (element,)
        elif isinstance(iterable_type, (CollectionType, ArrayType)):
            if len(iterators) == 2:
                bindings = (INT64, iterable_type.element)
            else:
                bindings = (iterable_type.element,)
        elif iterable_type == STRING:
            if len(iterators) == 2:
                bindings = (INT64, CHAR)
            else:
                bindings = (CHAR,)
        elif isinstance(iterable_type, UnknownType) and self.diagnostics:
            # The iterable has an error of its own; the body is still checked.
            bindings = (iterable_type, iterable_type)
        else:
            self._raise_error("Value is not iterable", iterable, TypeMismatchError, code="E0300")
        if len(iterators) not in {1, 2}:
            self._raise_error("for requires one or two bindings", node, code="E0376")
        if len(iterators) == 2 and len(bindings) != 2:
            self._raise_error("Indexed for requires key and value bindings", node, TypeMismatchError, code="E0376")
        symbols = self._written_constant_symbols(node.children[iterable_index + 1 :])  # type: ignore[attr-defined]
        for symbol in symbols:
            self._set_compile_time_integer(symbol, None)
        previous_scope = self.current_scope
        self._enter_scope()
        self._loop_depth += 1
        for iterator, binding_type in zip(iterators, bindings if len(iterators) == 2 else (bindings[0],), strict=False):
            self._record_type(iterator, binding_type)
            if iterator.value != "_":
                self.current_scope.define(
                    iterator.value, VariableSymbol(iterator.value, binding_type, is_mutable=True, is_initialized=True)
                )
        self._check_named_variables(node, iterable_type)  # type: ignore[attr-defined]
        for child in node.children[iterable_index + 1 :]:
            self._safe_visit(child)
        self._loop_depth -= 1
        self._leave_scope(previous_scope)
        for symbol in symbols:
            self._set_compile_time_integer(symbol, None)

    def _take_entry_apart(self, node: ASTNode) -> list[ASTNode]:
        """Loop over the entries, and make the names of the loop the first statement of its body."""
        names = node.value
        token = node.token
        name = f".for.{token.line}.{token.column}"
        entry = ASTNode(ASTType.IDENTIFIER, name, token=token)
        value = ASTNode(ASTType.IDENTIFIER, name, token=token)
        parts = [
            ASTNode(ASTType.WILDCARD_PATTERN, token=name.token)
            if name.value == "_"
            else ASTNode(ASTType.IDENTIFIER_PATTERN, name.value, token=name.token)
            for name in names
        ]
        if len(parts) == 1:
            parts.append(ASTNode(ASTType.WILDCARD_PATTERN, token=token))
        pattern = ASTNode(ASTType.TUPLE_PATTERN, children=parts, token=token)
        start = len(names) + 1 + node.metadata.get(CHECKS, 0)
        node.children.insert(start, ASTNode(ASTType.DESTRUCTURING_DECLARATION, children=[value, pattern], token=token))
        node.children[: len(names)] = node.value = [entry]
        return node.value

    def _visit_BreakStatement(self, node: ASTNode) -> None:
        if self._loop_depth == 0:
            self._raise_error("break outside loop", node, code="E0370")

    def _visit_ContinueStatement(self, node: ASTNode) -> None:
        if self._loop_depth == 0:
            self._raise_error("continue outside loop", node, code="E0370")

    def _visit_AssertStatement(self, node: ASTNode) -> None:
        condition = self._safe_visit(node.children[0])
        condition_type = self._node_type(condition)
        self._require_known(condition_type)
        if condition_type != BOOL:
            self._raise_error(
                f"assert requires bool condition, got {condition_type}", node, TypeMismatchError, code="E0300"
            )


__all__ = ["FlowAnalyzerMixin"]
