"""Lowering of async functions, `await`, `spawn`, `cancel`, and async entry points.

Tasks are stackful (src/runtime/tasks/): a Task body is compiled like a
synchronous function and runs on its own fiber, so `await` is a plain runtime
call that suspends the fiber. When the runtime reports that the current Task
was cancelled, the body leaves through its ordinary return path with a zero
result: due `finally` blocks run, locals are released, and the executor
discards the result.
"""

from __future__ import annotations

from dataclasses import replace
from collections.abc import Callable, Iterator
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import module_initializer_name
from src.analyzer.types import INT32, NONE, FunctionType, ResultType, SemanticType, TaskType
from src.codegen.tasks.frames import POINTER, TaskFrameCodegenMixin
from src.parser.schema import ASTNode, ASTType

UNIT = ir.Constant(ir.IntType(8), 0)


class TaskCodegenMixin(TaskFrameCodegenMixin):
    @staticmethod
    def _task_result_type(signature: FunctionType) -> SemanticType:
        """The eventual result of an async function; an async test declares it directly."""
        returns = signature.returns
        return returns.result if isinstance(returns, TaskType) else returns

    def _emit_async_function(
        self: Any, node: ASTNode, signature: FunctionType, function_name: str, type_substitutions: Any
    ) -> None:
        """Emit the body as `<name>.async`, then `<name>` itself, which returns the cold Task."""
        result_type = self._task_result_type(signature)
        body_name = f"{function_name}.async"
        self._emit_function(
            node, replace(signature, returns=result_type), body_name, type_substitutions, task_body=True
        )
        body = self.module.globals[body_name]
        public = self.module.globals.get(function_name)
        if not isinstance(public, ir.Function):
            public = ir.Function(self.module, self._callable_function_type(signature), name=function_name)
        kinds: list[SemanticType | None] = [None, *signature.parameters]
        if isinstance(signature.returns, TaskType):
            self._emit_task_factory(public, body, kinds, result_type)
            return

        # An async test keeps its synchronous signature: it runs its body under the executor.
        def emit(builder: ir.IRBuilder) -> None:
            task = self._emit_task_new(body, kinds, result_type, list(public.args))
            self._run_task(task)
            builder.call(self._task_runtime("sigil_task_release", ir.VoidType(), (POINTER,)), (task,))
            builder.ret_void()

        self._with_builder(public, emit)

    def _emit_async_local_function(
        self: Any, node: ASTNode, signature: FunctionType, function_name: str | None
    ) -> ir.Value:
        """Return the closure of an async local function: its factory with the body's environment."""
        name = function_name or self._module_symbol_name(f"local.{self._lambda_counter}")
        self._lambda_counter += 1
        result_type = self._task_result_type(signature)
        factory = ir.Function(self.module, self._callable_function_type(signature), name=name)
        body_closure = self._emit_local_function(
            node, replace(signature, returns=result_type), f"{name}.async", task_factory=factory
        )
        body = self.module.globals[f"{name}.async"]
        self._emit_task_factory(factory, body, [None, *signature.parameters], result_type)
        environment = self._builder.extract_value(body_closure, 1, name="async_local_environment")
        closure = self._builder.insert_value(
            ir.Constant(self._callable_value_type(signature), None), factory, 0, name="async_local_function"
        )
        return self._builder.insert_value(closure, environment, 1, name="async_local_closure")

    def _run_task(self: Any, task: ir.Value) -> ir.Value:
        """Run `task` as the root of the executor; exit with status 1 when it is cancelled.

        Returns the borrowed result box, valid until the caller releases `task`.
        """
        builder = self._builder
        slot = builder.alloca(POINTER, name="task_result")
        builder.store(ir.Constant(POINTER, None), slot)
        run_main = self._task_runtime("sigil_task_run_main", ir.IntType(8), (POINTER, POINTER.as_pointer()))
        status = builder.call(run_main, (task, slot), name="task_status")
        cancelled = builder.function.append_basic_block("task_cancelled")
        finished = builder.function.append_basic_block("task_finished")
        builder.cbranch(builder.icmp_unsigned("!=", status, ir.Constant(ir.IntType(8), 0)), cancelled, finished)
        builder.position_at_end(cancelled)
        builder.call(self._task_runtime("sigil_task_release", ir.VoidType(), (POINTER,)), (task,))
        builder.call(self._task_runtime("exit", ir.VoidType(), (ir.IntType(32),)), (ir.Constant(ir.IntType(32), 1),))
        builder.unreachable()
        builder.position_at_end(finished)
        return builder.load(slot, name="task_result_box")

    def _emit_async_main(self: Any, node: ASTNode) -> None:
        """Emit `main`: initialize modules, then run the body of `async main` as the root Task."""
        symbol = self._analysis["symbols"]["main"]
        # The analyzer types every main as its process status; the body returns what main declares.
        result_type = node.metadata["declared_return_type"]
        if isinstance(result_type, ResultType) and getattr(result_type.error, "name", None) != "PipelineError":
            raise self._error(f"async main cannot return {result_type} until std.io and std.net exist")
        body_name = "sigil.main.async"
        self._emit_function(node, replace(symbol.type, returns=result_type), body_name, task_body=True)
        body = self.module.globals[body_name]
        int32 = ir.IntType(32)
        function = ir.Function(self.module, ir.FunctionType(int32, ()), name="main")
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._expression_temporaries: list[tuple[ir.Value, SemanticType]] = []
        for module_name in self._module_initializers:
            function_name = module_initializer_name(module_name)
            initializer = self._task_runtime(function_name, ir.VoidType(), ())
            self._builder.call(initializer, ())
        if not self._module_initializers:
            self._emit_decorator_initializer_call()
        task = self._emit_task_new(body, [None], result_type, [self._null_environment()])
        box = self._run_task(task)
        status: ir.Value = ir.Constant(int32, 0)
        if result_type != NONE:
            value = self._builder.load(self._builder.bitcast(box, self._llvm_type(result_type).as_pointer()))
            status = value if result_type == INT32 else self._main_result_status(value)
        self._builder.call(self._task_runtime("sigil_task_release", ir.VoidType(), (POINTER,)), (task,))
        self._builder.ret(status)

    def _emit_task_scope(self: Any, node: ASTNode, emit: Callable[[], ir.Value]) -> ir.Value:
        """Emit a `handle` of an async body that spawns: its Tasks join before the handle returns."""
        if not self._in_task_body or not _spawns(node):
            return emit()
        scope = self._builder.call(self._task_runtime("sigil_task_scope_open", POINTER, ()), (), name="task_scope")
        self._task_scopes.append((self._builder.function, scope))
        try:
            value = emit()
        finally:
            self._task_scopes.pop()
        close = self._task_runtime("sigil_task_scope_close", ir.IntType(8), (POINTER, ir.IntType(8)))
        cancelled = self._builder.call(close, (scope, ir.Constant(ir.IntType(8), 0)), name="scope_cancelled")
        cancel_block = self._builder.function.append_basic_block("scope_cancel")
        joined_block = self._builder.function.append_basic_block("scope_joined")
        self._builder.cbranch(
            self._builder.icmp_unsigned("!=", cancelled, ir.Constant(ir.IntType(8), 0)), cancel_block, joined_block
        )
        self._builder.position_at_end(cancel_block)
        temporaries = list(self._expression_temporaries)
        semantic_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        if node.metadata.get("owned_typeops_result"):
            self._release_expression_temporary(value, semantic_type)
        elif semantic_type not in (None, NONE):
            self._release_managed(value, semantic_type)
        self._emit_cancel_exit()
        self._expression_temporaries = temporaries
        self._builder.position_at_end(joined_block)
        return value

    def _close_task_scopes(self: Any) -> None:
        """Join the scopes this function still has open, before an early exit leaves them."""
        close = self._task_runtime("sigil_task_scope_close", ir.IntType(8), (POINTER, ir.IntType(8)))
        for function, scope in reversed(self._task_scopes):
            if function is self._builder.function:
                self._builder.call(close, (scope, ir.Constant(ir.IntType(8), 0)))

    def _emit_cancel_exit(self: Any) -> None:
        """Leave the running Task body after a cancellation, through its ordinary return path."""
        if not self._in_task_body:
            raise self._error("a Task can only suspend inside an async function body")
        self._close_task_scopes()
        return_type = self._current_return_type
        value = (
            ir.Constant(ir.IntType(32), 0) if return_type == NONE else ir.Constant(self._llvm_type(return_type), None)
        )
        self._emit_return_exit(value, False)

    def _emit_await(self: Any, node: ASTNode) -> ir.Value:
        task_node = node.children[0]
        result_type = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        task = self._emit_expression(task_node)
        release = self._task_runtime("sigil_task_release", ir.VoidType(), (POINTER,))
        if self._junction_expression_is_borrowed(task_node):
            # Another Task may drop the stored handle while this one waits; the result lives with the handle.
            self._builder.call(self._task_runtime("sigil_task_retain", ir.VoidType(), (POINTER,)), (task,))
        slot = self._entry_alloca(POINTER, "await_result")
        await_task = self._task_runtime("sigil_task_await", ir.IntType(8), (POINTER, POINTER.as_pointer()))
        cancelled = self._builder.call(await_task, (task, slot), name="await_cancelled")
        cancel_block = self._builder.function.append_basic_block("await_cancel")
        resume_block = self._builder.function.append_basic_block("await_resume")
        self._builder.cbranch(
            self._builder.icmp_unsigned("!=", cancelled, ir.Constant(ir.IntType(8), 0)), cancel_block, resume_block
        )
        self._builder.position_at_end(cancel_block)
        temporaries = list(self._expression_temporaries)
        self._builder.call(release, (task,))
        self._emit_cancel_exit()
        self._expression_temporaries = temporaries
        self._builder.position_at_end(resume_block)
        node.metadata.pop("owned_typeops_result", None)
        if result_type == NONE:
            self._builder.call(release, (task,))
            return UNIT
        box = self._builder.load(slot, name="await_box")
        value = self._builder.load(self._builder.bitcast(box, self._llvm_type(result_type).as_pointer()))
        if self._type_ops_contains_complex(result_type):
            value = self._acquire_value(value, result_type)
            node.metadata["owned_typeops_result"] = True
            self._track_expression_temporary(value, result_type)
        else:
            self._retain_managed(value, result_type)
        self._builder.call(release, (task,))
        return value

    def _emit_task_builtin(self: Any, node: ASTNode) -> ir.Value:
        """`spawn(task)` returns the same handle, now owned by the caller; `cancel(task)` returns None."""
        task_node = node.children[0]
        task = self._emit_expression(task_node)
        borrowed = self._junction_expression_is_borrowed(task_node)
        if node.metadata["task_builtin"] == "cancel":
            self._builder.call(self._task_runtime("sigil_task_cancel", ir.VoidType(), (POINTER,)), (task,))
            if not borrowed:
                self._builder.call(self._task_runtime("sigil_task_release", ir.VoidType(), (POINTER,)), (task,))
            return UNIT
        self._builder.call(self._task_runtime("sigil_task_spawn", ir.VoidType(), (POINTER,)), (task,))
        if borrowed:
            self._builder.call(self._task_runtime("sigil_task_retain", ir.VoidType(), (POINTER,)), (task,))
        return task


def _spawns(node: ASTNode) -> bool:
    """True when a builtin `spawn` runs in the node itself, outside nested functions."""
    return any(item.metadata.get("task_builtin") == "spawn" for item in _lexical_nodes(node))


def _lexical_nodes(node: ASTNode) -> Iterator[ASTNode]:
    pending: list[Any] = [node]
    while pending:
        item = pending.pop()
        if not isinstance(item, ASTNode) or item.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}:
            continue
        yield item
        pending.extend(item.children)
        if isinstance(item.value, (ASTNode, list)):
            pending.extend(item.value if isinstance(item.value, list) else [item.value])


__all__ = ["TaskCodegenMixin"]
