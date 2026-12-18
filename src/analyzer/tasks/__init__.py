"""Semantic rules for async functions, `await`, `spawn`, `cancel`, and `Task[T]`."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import fields
from typing import Any

from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import FunctionSymbol, qualified_codegen_name
from src.analyzer.types import NONE, FunctionType, RecordType, ResultType, SemanticType, TaskType, UnknownType
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType

TASK_BUILTINS = frozenset({"spawn", "cancel"})
# `async main` may also fail with these records, matched by std module identity, never by bare name.
ASYNC_MAIN_ERRORS = (
    RecordType(qualified_codegen_name("std.io", "IoError")),
    RecordType(qualified_codegen_name("std.net", "NetError")),
)
# Nodes whose children are a statement list.
STATEMENT_BLOCKS = frozenset(
    {
        ASTType.FUNCTION_DECLARATION,
        ASTType.MAIN_DECLARATION,
        ASTType.IF_STATEMENT,
        ASTType.ELSE_IF_STATEMENT,
        ASTType.ELSE_STATEMENT,
        ASTType.LOOP_STATEMENT,
        ASTType.FOR_STATEMENT,
        ASTType.CATCH_CLAUSE,
        ASTType.FINALLY_CLAUSE,
        ASTType.HANDLER_CLAUSE,
    }
)
# Nodes that visit the statements of their branches, arms, or clauses themselves.
BRANCHING_STATEMENTS = frozenset(
    {ASTType.CONDITIONAL_STATEMENT, ASTType.MATCH_STATEMENT, ASTType.TRY_STATEMENT, ASTType.HANDLE_EXPRESSION}
)
DISCARDED_TASK = "E0309"
TASK_SOURCES = frozenset(
    {
        ASTType.CALL_EXPRESSION,
        ASTType.CLASS_MEMBER_ACCESS,
        ASTType.AWAIT_EXPRESSION,
        ASTType.TERNARY_EXPRESSION,
        ASTType.MATCH_EXPRESSION,
        ASTType.HANDLE_EXPRESSION,
        ASTType.PIPE_EXPRESSION,
    }
)


class TaskAnalyzerMixin:
    _visit_parent: ASTNode | None

    def visit(self: Any, node: ASTNode) -> Any:
        parent = self._visit_parent
        self._visit_parent = node
        try:
            result = super().visit(node)  # type: ignore[misc]
        finally:
            self._visit_parent = parent
        if isinstance(self.node_types.get(id(node)), TaskType) and self._discards_task(node, parent):
            self._raise_error(
                "Task is discarded without running",
                node,
                code=DISCARDED_TASK,
                note="Calling an async function creates a cold Task; its body runs only when awaited or spawned",
                help="await it, spawn it, or discard it explicitly with 'let _ = ...'",
            )
        return result

    def _discards_task(self: Any, node: ASTNode, parent: ASTNode | None) -> bool:
        # Only an expression that makes a Task can discard a cold one; a spawned Task already runs.
        if node.type not in TASK_SOURCES or node.metadata.get("task_builtin") == "spawn":
            return False
        if parent is None:
            statements = self._ast.get("body", [])
        elif parent.type in STATEMENT_BLOCKS:
            statements = parent.children
        elif parent.type in BRANCHING_STATEMENTS:
            # A `try` keeps its body in its value; a handled expression is a value, not a statement.
            statements = [
                *(parent.value if parent.type == ASTType.TRY_STATEMENT else ()),
                *(
                    statement
                    for branch in parent.children
                    if parent.type != ASTType.HANDLE_EXPRESSION or branch.type == ASTType.HANDLER_CLAUSE
                    for statement in branch.children
                ),
            ]
        else:
            return False
        return any(statement is node for statement in statements)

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
            self._raise_error(f"Task expects 1 type argument, got {len(arguments)}", node)
        if node.metadata.get("effects"):
            self._raise_error(
                "Task types cannot carry effects",
                node,
                help="Handle the effects inside the async function body",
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
            )
        if self._class_stack and declaration.name == "new":
            self._raise_error("Constructor 'new' cannot be async", node)

    def _is_async_main_result(self: Any, node: ASTNode, return_type: SemanticType) -> bool:
        return (
            node.value.is_async
            and isinstance(return_type, ResultType)
            and return_type.success == NONE
            and return_type.error in ASYNC_MAIN_ERRORS
        )

    @staticmethod
    def _main_return_error(node: ASTNode) -> str:
        if node.value.is_async:
            return (
                "async main must return None, int32, Result[None, PipelineError], "
                "Result[None, IoError], or Result[None, NetError]"
            )
        return "main must return None, int32, or Result[None, PipelineError]"

    def _reject_task_set_element(self: Any, element: SemanticType, node: ASTNode) -> None:
        if contains_task(element):
            self._raise_error(f"Set element type '{element}' is not hashable", node)

    def _check_blocking_in_async(self: Any, node: ASTNode) -> None:
        if self._in_async_context():
            self._raise_error(
                "Blocking call in async fn would stop every Task",
                node,
                help="Use std.io.read_line() instead of input()",
            )

    def _visit_AwaitExpression(self: Any, node: ASTNode) -> ASTNode:
        self._uses_async = True
        if not self._in_async_context():
            self._raise_error("await is only valid inside async fn", node)
        if self._in_finally:
            self._raise_error("await is not allowed inside finally", node)
        value = self._visit_expecting(node.children[0], None)
        value_type = self._node_type(value)
        if isinstance(value_type, UnknownType):
            self._record_type(node, value_type)
            return node
        if not isinstance(value_type, TaskType):
            self._raise_error(f"await expects a Task, got {value_type}", node, TypeMismatchError, code="E0300")
        self._record_type(node, value_type.result)
        return node

    def _visit_CallExpression(self: Any, node: ASTNode) -> ASTNode:
        name = str(node.value)
        symbol = self.current_scope.lookup(name) if name in TASK_BUILTINS else None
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
            )
        task = self._safe_visit(node.children[0])
        task_type = self._node_type(task)
        if isinstance(task_type, UnknownType):
            self._record_type(node, task_type)
            return node
        if not isinstance(task_type, TaskType):
            self._raise_error(f"{name} expects a Task, got {task_type}", node, TypeMismatchError, code="E0307")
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


def contains_task(semantic_type: SemanticType) -> bool:
    """True when a value of this type holds a Task, which has no `==`."""
    if isinstance(semantic_type, TaskType):
        return True
    if isinstance(semantic_type, FunctionType):
        return False
    for field in fields(semantic_type):
        value = getattr(semantic_type, field.name)
        if any(
            isinstance(item, SemanticType) and contains_task(item)
            for item in (value if isinstance(value, tuple) else (value,))
        ):
            return True
    return False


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


__all__ = ["ASYNC_MAIN_ERRORS", "TASK_BUILTINS", "TaskAnalyzerMixin", "contains_task"]
