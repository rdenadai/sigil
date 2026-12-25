"""Semantic rules for async functions, `await`, `spawn`, `cancel`, and `Task[T]`."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import fields
from typing import Any

from src.analyzer.schema import TypeMismatchError
from src.analyzer.standard import (
    IO_ERROR,
    MATRIX_ERROR,
    NET_ERROR,
    PROCESS_ERROR,
    RANDOM_ERROR,
    SHARED_ERROR,
    WORKER_ERROR,
)
from src.analyzer.symbols import FunctionSymbol, HandleSymbol, RecordSymbol
from src.analyzer.types import (
    NONE,
    CollectionType,
    FunctionType,
    GenericType,
    EnumType,
    HandleType,
    MapType,
    MatrixType,
    RecordType,
    ResultType,
    SemanticType,
    TaskType,
    TypeParameterType,
    UnionType,
    UnknownType,
    JSON_NAME,
    is_json,
)
from src.analyzer.core_protocols import ERROR, PIPELINE_ERROR
from src.analyzer.type_system.rows import is_row_type
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType

TASK_BUILTINS = frozenset({"spawn", "cancel"})
# `async main` may also fail with these errors, matched by std module identity, never by bare name.
ASYNC_MAIN_ERRORS = (
    PIPELINE_ERROR,
    IO_ERROR,
    NET_ERROR,
    PROCESS_ERROR,
    SHARED_ERROR,
    WORKER_ERROR,
    MATRIX_ERROR,
    RANDOM_ERROR,
    ERROR,
)
SYNC_MAIN_ERRORS = (PIPELINE_ERROR, IO_ERROR, SHARED_ERROR, WORKER_ERROR, MATRIX_ERROR, RANDOM_ERROR, ERROR)
# Nodes whose children are a statement list.
STATEMENT_BLOCKS = frozenset(
    {
        ASTType.FUNCTION_DECLARATION,
        ASTType.MAIN_DECLARATION,
        ASTType.CLASS_METHOD,
        ASTType.IF_STATEMENT,
        ASTType.ELSE_IF_STATEMENT,
        ASTType.ELSE_STATEMENT,
        ASTType.LOOP_STATEMENT,
        ASTType.CATCH_CLAUSE,
        ASTType.FINALLY_CLAUSE,
        ASTType.HANDLER_CLAUSE,
    }
)
DISCARDED_TASK = "E0309"
DISCARDED_RESULT = "E0437"
EXPRESSION_STATEMENT = "expression_statement"
MATCH_ARM_VALUE = "match_arm"
DEFERRED_HANDLE_COMPARISON = "deferred_handle_comparison"
DEFERRED_HANDLE_PROTOCOL_VALUE = "deferred_handle_protocol_value"
TASK_SOURCES = frozenset(
    {
        ASTType.CALL_EXPRESSION,
        ASTType.CLASS_MEMBER_ACCESS,
        ASTType.AWAIT_EXPRESSION,
        ASTType.TERNARY_EXPRESSION,
        ASTType.MATCH_EXPRESSION,
        ASTType.HANDLE_EXPRESSION,
        ASTType.PIPE_EXPRESSION,
        ASTType.COALESCE_EXPRESSION,
    }
)
RESULT_SOURCES = TASK_SOURCES | {ASTType.PERFORM_EXPRESSION, ASTType.TRY_EXPRESSION}


class TaskAnalyzerMixin:
    def _analyze_bodies(self: Any) -> Any:
        _tag_expression_statements(self._ast.get("body", []))
        return super()._analyze_bodies()  # type: ignore[misc]

    def visit(self: Any, node: ASTNode) -> Any:
        result = super().visit(node)  # type: ignore[misc]
        if isinstance(self.node_types.get(id(node)), TaskType) and _discards_task(node):
            self._raise_error(
                "Task is discarded without running",
                node,
                code=DISCARDED_TASK,
                note="Calling an async function creates a cold Task; its body runs only when awaited or spawned",
                help="await it, spawn it, or discard it explicitly with 'let _ = ...'",
            )
        if _discards_result(node, self.node_types.get(id(node))):
            place = "`let _ = match ...`" if node.metadata[EXPRESSION_STATEMENT] == MATCH_ARM_VALUE else "`let _ = ...`"
            self._raise_error(
                "A failure would go unseen: this Result is discarded",
                node,
                code=DISCARDED_RESULT,
                help=f"Pass the error on with `try`, look at it with `match`, or discard it on purpose with {place}",
            )
        return result

    def _in_async_context(self: Any) -> bool:
        return bool(self._async_contexts) and self._async_contexts[-1]

    def _task_returns(self: Any, declaration: ASTFunctionDeclaration, returns: SemanticType) -> SemanticType:
        """Return the type a call produces: an async fn returning `T` gives a cold `Task[T]`."""
        if not declaration.is_async:
            return returns
        self._uses_async = True
        return TaskType(returns)

    def _task_type_from_ast(self: Any, arguments: tuple[SemanticType, ...], node: ASTNode) -> TaskType:
        self._uses_async = True
        if len(arguments) != 1:
            self._raise_error(f"Task expects 1 type argument, got {len(arguments)}", node, code="E0374")
        if node.metadata.get("effects"):
            self._raise_error(
                "Task types cannot carry effects",
                node,
                help="Handle the effects inside the async function body",
                code="E0374",
            )
        return TaskType(arguments[0])

    def _validate_async_declaration(self: Any, declaration: ASTFunctionDeclaration, node: ASTNode) -> None:
        if not declaration.is_async:
            return
        self._uses_async = True
        if declaration.effects:
            self._raise_error(
                "async functions cannot declare effects",
                node,
                help="Handle the effects inside the async function body",
                code="E0374",
            )
        if self._class_stack and declaration.name == "new":
            self._raise_error("Constructor 'new' cannot be async", node, code="E0374")

    def _is_std_main_result(self: Any, node: ASTNode, return_type: SemanticType) -> bool:
        return (
            isinstance(return_type, ResultType)
            and return_type.success == NONE
            and return_type.error in (ASYNC_MAIN_ERRORS if node.value.is_async else SYNC_MAIN_ERRORS)
        )

    @staticmethod
    def _main_return_error(node: ASTNode) -> str:
        if node.value.is_async:
            return (
                "async main must return None, int32, Result[None, PipelineError], "
                "Result[None, IoError], Result[None, NetError], Result[None, ProcessError], "
                "Result[None, SharedError], Result[None, WorkerError], Result[None, MatrixError], "
                "Result[None, RandomError], or Result[None, Error]"
            )
        return (
            "main must return None, int32, Result[None, PipelineError], Result[None, IoError], "
            "Result[None, SharedError], Result[None, WorkerError], Result[None, MatrixError], "
            "Result[None, RandomError], or Result[None, Error]"
        )

    def _held_handle(self: Any, semantic_type: SemanticType, seen: set[SemanticType] | None = None) -> str | None:
        """The kind of handle, such as Task, that a value of this type holds directly or through record fields."""
        if isinstance(semantic_type, MatrixType):
            return None  # It compares and hashes by content, as a list does.
        seen = set() if seen is None else seen
        if isinstance(semantic_type, HandleType) and not isinstance(semantic_type, EnumType):
            return semantic_type.kind
        if isinstance(semantic_type, FunctionType) or semantic_type in seen:
            return None
        seen.add(semantic_type)  # The first handle ends the search, so one search needs each type once.
        if isinstance(semantic_type, EnumType):
            parts = [kind for name in semantic_type.variants() for kind in semantic_type.fields(name).values()]
        else:
            parts = [*_type_parts(semantic_type), *self._record_field_types(semantic_type)]
        return next((kind for part in parts if (kind := self._held_handle(part, seen))), None)

    def _record_field_types(self: Any, semantic_type: SemanticType) -> list[SemanticType]:
        record_type = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
        if not isinstance(record_type, RecordType):
            return []
        symbol = self._type_symbol(record_type)
        if not isinstance(symbol, RecordSymbol):
            return []
        bindings = (
            dict(zip(symbol.type_parameters, semantic_type.arguments, strict=True))
            if isinstance(semantic_type, GenericType)
            else {}
        )
        return [self._substitute_type(field.type, bindings) for field in symbol.fields.values()]

    def _check_handle_comparison(
        self: Any, operator: str, left: SemanticType, right: SemanticType, node: ASTNode
    ) -> None:
        # Comparing an Option with None tests presence, not the handle itself.
        if (
            operator in {"==", "!="}
            and NONE in (left, right)
            and not isinstance(right if left == NONE else left, UnionType)
        ):
            return
        if kind := self._held_handle(left) or self._held_handle(right):
            self._raise_error(f"{kind} values have no ==", node, TypeMismatchError, code="E0300")
        self._require_equality(left, node)
        if right != left:
            self._require_equality(right, node)
        if _mentions_type_parameter(left) or _mentions_type_parameter(right):
            node.metadata[DEFERRED_HANDLE_COMPARISON] = (operator, left, right)

    def _check_specialized_handle_rules(
        self: Any, body_node: ASTNode, body_type: SemanticType | None, bindings: dict[str, SemanticType], call: ASTNode
    ) -> None:
        """Repeat the handle bans of a generic body once its type parameters are known."""
        if body_type is not None:
            for part in all_parts(body_type):  # The caller gives the type with the bindings in it.
                if isinstance(part, CollectionType) and part.name.startswith("set["):
                    self._reject_handle_set_element(part.element, call)
                elif isinstance(part, MapType) and self._held_handle(part.key):
                    self._raise_error(f"Map key type '{part.key}' is not hashable", call, code="E0305")
        for conversion in body_node.metadata.get(DEFERRED_HANDLE_PROTOCOL_VALUE, ()):
            target, value = (self._substitute_type(part, bindings) for part in conversion)
            self._reject_handle_protocol_value(target, value, call)
        comparison = body_node.metadata.get(DEFERRED_HANDLE_COMPARISON)
        if comparison is not None:
            operator, left, right = comparison
            if operator == "hash":
                self._validate_hashable_key(self._substitute_type(left, bindings), call, use="Hashed value")
                return
            self._check_handle_comparison(
                operator, self._substitute_type(left, bindings), self._substitute_type(right, bindings), call
            )

    def _reject_handle_protocol_value(self: Any, target: SemanticType, value: SemanticType, node: ASTNode) -> None:
        """A protocol or row value compares and hashes a record by content, which a handle inside cannot support."""
        record = value.base if isinstance(value, GenericType) else value
        # A bare `T: Named` can become a record that holds a handle too, so any type parameter defers the check.
        if _mentions_type_parameter(value) and node is not None:
            # One node can convert several values, such as the elements of a list literal.
            conversions = node.metadata.get(DEFERRED_HANDLE_PROTOCOL_VALUE, ())
            if (target, value) not in conversions:
                node.metadata[DEFERRED_HANDLE_PROTOCOL_VALUE] = (*conversions, (target, value))
        self._reject_unboxed_value(target, value, node)
        if isinstance(record, RecordType) and (handle := self._held_handle(value)):
            kind = "row type" if is_row_type(target) else "protocol"
            self._raise_error(
                f"Record '{value}' holds a {handle}, so it cannot become a value of {kind} '{target}'",
                node,
                TypeMismatchError,
                code="E0300",
                note=f"Protocol and row values compare and hash the record they hold, and {handle} values have no ==",
                help=f"Keep the record type, or keep the {handle} outside the record",
            )

    def _reject_handle_type_value(self: Any, symbol: object, node: ASTNode) -> None:
        if isinstance(symbol, HandleSymbol) and is_json(symbol.type):
            self._raise_error(
                f"{symbol.name} is a type, not a value",
                node,
                TypeMismatchError,
                code="E0300",
                help=f"Write the value where a {symbol.name} is expected, as in `let note: {symbol.name} = 'text'`",
            )
        if isinstance(symbol, HandleSymbol):
            self._raise_error(
                f"{symbol.name} is an opaque type: it cannot be constructed or used as a value",
                node,
                TypeMismatchError,
                code="E0300",
                help=f"Only functions of its module return a {symbol.name}",
            )

    def _reject_handle_set_element(self: Any, element: SemanticType, node: ASTNode) -> None:
        if self._held_handle(element):
            self._raise_error(f"Set element type '{element}' is not hashable", node, code="E0305")

    def _check_blocking_in_async(self: Any, node: ASTNode) -> None:
        if self._in_async_context():
            self._raise_error(
                "Blocking call in async fn would stop every Task",
                node,
                help="Await io.read_line() from std.files.io instead of calling input()"
                if node.value == "input"
                else "The call reads input, uses files, or computes for long. Await io.read_line(), io.read_text() or "
                "io.write_text() instead, or do it in a worker",
                code="E0374",
            )

    def _visit_AwaitExpression(self: Any, node: ASTNode) -> ASTNode:
        self._uses_async = True
        if not self._in_async_context():
            self._raise_error("await is only valid inside async fn", node, code="E0374")
        if self._in_finally:
            self._raise_error("await is not allowed inside finally", node, code="E0374")
        if self._handle_depth:
            self._raise_error(
                "await is not allowed inside a handle expression",
                node,
                note="A Task cannot suspend while an effect handler is active",
                help="await before the handle, and pass the result in",
                code="E0374",
            )
        value = self._visit_expecting(node.children[0], None)
        value_type = self._node_type(value)
        if isinstance(value_type, UnknownType):
            self._record_type(node, value_type)
            return node
        if not isinstance(value_type, TaskType):
            self._raise_error(
                f"await expects a Task, got {value_type}",
                node,
                TypeMismatchError,
                code="E0300",
            )
        self._record_type(node, value_type.result)
        return node

    def _visit_HandleExpression(self: Any, node: ASTNode) -> ASTNode:
        self._handle_depth += 1
        try:
            return super()._visit_HandleExpression(node)  # type: ignore[misc]
        finally:
            self._handle_depth -= 1

    def _visit_CallExpression(self: Any, node: ASTNode) -> ASTNode:
        name = str(node.value)
        symbol = None
        if name in TASK_BUILTINS:
            # `worker.spawn(...)` names a member of a module, and the module access has already found it.
            symbol = node.metadata.get("resolved_symbol") or self.current_scope.lookup(name)
        if not (isinstance(symbol, FunctionSymbol) and symbol.is_builtin):
            return super()._visit_CallExpression(node)  # type: ignore[misc]
        self._uses_async = True
        node.metadata["resolved_symbol"] = symbol
        node.metadata["is_builtin_call"] = True
        node.metadata["task_builtin"] = name
        if len(node.children) != 1 or node.children[0].type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}:
            self._raise_error(f"{name} expects one positional Task argument", node, code="E0306")
        if name == "spawn" and not self._in_async_context():
            self._raise_error(
                "spawn is only valid inside async fn",
                node,
                help="Spawn from an async function, or await the Task there",
                code="E0374",
            )
        task = self._safe_visit(node.children[0])
        task_type = self._node_type(task)
        if isinstance(task_type, UnknownType):
            self._record_type(node, task_type)
            return node
        if not isinstance(task_type, TaskType):
            self._raise_error(
                f"{name} expects a Task, got {task_type}",
                node,
                TypeMismatchError,
                code="E0307",
            )
        self._record_type(node, task_type if name == "spawn" else NONE)
        return node

    def _mark_async_test(self: Any, function: ASTNode) -> None:
        """A test body that awaits or calls builtin `spawn` runs under the executor, like async main."""
        spawn = self.current_scope.lookup("spawn")
        builtin_spawn = isinstance(spawn, FunctionSymbol) and spawn.is_builtin
        if any(
            node.type == ASTType.AWAIT_EXPRESSION
            or builtin_spawn
            and node.type == ASTType.CALL_EXPRESSION
            and node.value == "spawn"
            for node in _lexical_nodes(function.children)
        ):
            function.value.is_async = True


def _discards_task(node: ASTNode) -> bool:
    # Only an expression that makes a Task can discard a cold one; a spawned Task already runs.
    return node.metadata.get(EXPRESSION_STATEMENT, False) and node.type in TASK_SOURCES and not _spawned(node)


def _discards_result(node: ASTNode, semantic_type: SemanticType | None) -> bool:
    """True for a statement that drops a Result, or the only handle of a spawned Task that gives one."""
    if isinstance(semantic_type, TaskType) and _spawned(node):
        semantic_type = semantic_type.result
    return (
        isinstance(semantic_type, ResultType)
        and node.metadata.get(EXPRESSION_STATEMENT, False)
        and node.type in RESULT_SOURCES
    )


def _spawned(node: ASTNode) -> bool:
    """True when every value the expression can produce comes from builtin spawn."""
    if node.type == ASTType.TERNARY_EXPRESSION:
        return all(_spawned(branch) for branch in node.children[1:])
    if node.type == ASTType.MATCH_EXPRESSION:
        return all(_spawned(arm.children[-1]) for arm in node.children if arm.type == ASTType.MATCH_ARM)
    return node.metadata.get("task_builtin") == "spawn"


def _statement_lists(node: ASTNode) -> Iterator[list[Any]]:
    if node.type in STATEMENT_BLOCKS:
        yield node.children
    elif node.type == ASTType.FOR_STATEMENT:
        yield node.children[len(node.value) + 1 :]
    elif node.type == ASTType.TRY_STATEMENT:
        yield node.value
    elif node.type == ASTType.MATCH_STATEMENT:
        yield [arm.children[-1] for arm in node.children if arm.type == ASTType.MATCH_ARM]


def _tag_expression_statements(body: list[Any]) -> None:
    """Mark every statement of every block, so the analyzer knows which values are dropped."""
    pending: list[Any] = [*body]
    for statement in body:
        if isinstance(statement, ASTNode):
            statement.metadata[EXPRESSION_STATEMENT] = True
    while pending:
        node = pending.pop()
        if not isinstance(node, ASTNode):
            continue
        mark = MATCH_ARM_VALUE if node.type == ASTType.MATCH_STATEMENT else True
        for statements in _statement_lists(node):
            for statement in statements:
                if isinstance(statement, ASTNode):
                    statement.metadata[EXPRESSION_STATEMENT] = mark
        pending.extend(node.children)
        if isinstance(node.value, ASTNode):
            pending.append(node.value)
        elif isinstance(node.value, list):
            pending.extend(node.value)


def all_parts(semantic_type: SemanticType) -> Iterator[SemanticType]:
    yield semantic_type
    if not isinstance(semantic_type, FunctionType) and semantic_type.name != JSON_NAME:
        for part in _type_parts(semantic_type):
            yield from all_parts(part)


def _mentions_type_parameter(semantic_type: SemanticType) -> bool:
    return any(isinstance(part, TypeParameterType) for part in all_parts(semantic_type))


def _type_parts(semantic_type: SemanticType) -> Iterator[SemanticType]:
    for field in fields(semantic_type):
        value = getattr(semantic_type, field.name)
        for item in value if isinstance(value, tuple) else (value,):
            if isinstance(item, SemanticType):
                yield item


def _lexical_nodes(nodes: Iterable[Any]) -> Iterator[ASTNode]:
    """Yield the nodes of a body, without entering nested functions or lambdas, nor method calls."""
    pending = list(nodes)
    while pending:
        node = pending.pop()
        if not isinstance(node, ASTNode) or node.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
            continue
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            # `obj.spawn()` names a method, not the builtin: keep only its arguments.
            pending.extend(
                argument
                for member in node.children
                for argument in (member.children if member.type == ASTType.CALL_EXPRESSION else (member,))
            )
            continue
        yield node
        pending.extend(node.children)
        if isinstance(node.value, ASTNode):
            pending.append(node.value)
        elif isinstance(node.value, list):
            pending.extend(node.value)


__all__ = ["ASYNC_MAIN_ERRORS", "TASK_BUILTINS", "TaskAnalyzerMixin", "all_parts"]
