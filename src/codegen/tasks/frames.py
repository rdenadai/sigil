"""Task frames: the heap block that keeps an async call's arguments until its Task runs.

An async function lowers to two LLVM functions. Its body, `<name>.async`, is
compiled like a synchronous function that returns the eventual result `T`.
The public `<name>` copies its arguments into a frame and returns a cold Task
whose entry calls the body on the Task's fiber and boxes the result. The
executor releases the frame when the Task finishes, or with the Task while it
is still cold, and releases the boxed result with the Task.
"""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import NONE, SemanticType

POINTER = ir.IntType(8).as_pointer()
CALLBACK = ir.FunctionType(ir.VoidType(), (POINTER,))
BODY = ir.FunctionType(POINTER, (POINTER,))


class TaskFrameCodegenMixin:
    def _task_runtime(self: Any, name: str, returns: ir.Type, parameters: tuple[ir.Type, ...]) -> ir.Function:
        return self.module.globals.get(name) or ir.Function(self.module, ir.FunctionType(returns, parameters), name)

    def _size_of(self: Any, builder: ir.IRBuilder, llvm_type: ir.Type) -> ir.Value:
        end = builder.gep(ir.Constant(llvm_type.as_pointer(), None), [ir.Constant(ir.IntType(32), 1)])
        return builder.ptrtoint(end, ir.IntType(64))

    def _with_builder(self: Any, function: ir.Function, emit: Any) -> None:
        """Emit into a fresh helper function, keeping the caller's builder."""
        saved = self._builder
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        try:
            emit(self._builder)
        finally:
            self._builder = saved

    def _retain_task_value(self: Any, value: ir.Value, semantic_type: SemanticType | None) -> ir.Value:
        """Take a reference for the frame; `None` marks a closure environment."""
        if semantic_type is None:
            self._builder.call(self._task_runtime("sigil_closure_retain", ir.VoidType(), (POINTER,)), (value,))
            return value
        if self._type_ops_contains_complex(semantic_type):
            return self._acquire_value(value, semantic_type)
        self._retain_managed(value, semantic_type)
        return value

    def _release_task_value(self: Any, value: ir.Value, semantic_type: SemanticType | None) -> None:
        if semantic_type is None:
            self._builder.call(self._task_runtime("sigil_closure_release", ir.VoidType(), (POINTER,)), (value,))
        elif self._type_ops_contains_complex(semantic_type):
            self._release_typeops_value(value, semantic_type)
        else:
            self._release_managed(value, semantic_type)

    def _task_callbacks(
        self: Any, body: ir.Function, kinds: list[SemanticType | None], result_type: SemanticType
    ) -> tuple[ir.IdentifiedStructType, ir.Function, ir.Function, ir.Value]:
        """Return the frame type, the Task entry, the frame release, and the result release (or null)."""
        name = body.name
        frame_type = self.module.context.get_identified_type(f"sigil.task.frame.{name}")
        if frame_type.is_opaque:
            frame_type.set_body(*(argument.type for argument in body.args))
        entry = ir.Function(self.module, BODY, name=f"{name}.task")
        entry.linkage = "private"
        release_frame = ir.Function(self.module, CALLBACK, name=f"{name}.task.frame.release")
        release_frame.linkage = "private"

        def fields(builder: ir.IRBuilder, frame: ir.Value) -> list[ir.Value]:
            typed = builder.bitcast(frame, frame_type.as_pointer())
            return [
                builder.load(builder.gep(typed, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]))
                for index in range(len(kinds))
            ]

        def emit_entry(builder: ir.IRBuilder) -> None:
            result = builder.call(body, fields(builder, entry.args[0]))
            if result_type == NONE:
                builder.ret(ir.Constant(POINTER, None))
                return
            malloc = self._task_runtime("malloc", POINTER, (ir.IntType(64),))
            box = builder.call(malloc, (self._size_of(builder, result.type),))
            builder.store(result, builder.bitcast(box, result.type.as_pointer()))
            builder.ret(box)

        def emit_release_frame(builder: ir.IRBuilder) -> None:
            for value, kind in zip(fields(builder, release_frame.args[0]), kinds, strict=True):
                self._release_task_value(value, kind)
            builder.call(self._task_runtime("free", ir.VoidType(), (POINTER,)), (release_frame.args[0],))
            builder.ret_void()

        self._with_builder(entry, emit_entry)
        self._with_builder(release_frame, emit_release_frame)
        if result_type == NONE:
            return frame_type, entry, release_frame, ir.Constant(CALLBACK.as_pointer(), None)
        release_result = ir.Function(self.module, CALLBACK, name=f"{name}.task.result.release")
        release_result.linkage = "private"

        def emit_release_result(builder: ir.IRBuilder) -> None:
            box = release_result.args[0]
            value = builder.load(builder.bitcast(box, body.function_type.return_type.as_pointer()))
            self._release_task_value(value, result_type)
            builder.call(self._task_runtime("free", ir.VoidType(), (POINTER,)), (box,))
            builder.ret_void()

        self._with_builder(release_result, emit_release_result)
        return frame_type, entry, release_frame, release_result

    def _emit_task_new(
        self: Any,
        body: ir.Function,
        kinds: list[SemanticType | None],
        result_type: SemanticType,
        arguments: list[ir.Value],
    ) -> ir.Value:
        """Copy `arguments` into a new frame and return a cold Task that calls `body` with them."""
        frame_type, entry, release_frame, release_result = self._task_callbacks(body, kinds, result_type)
        builder = self._builder
        malloc = self._task_runtime("malloc", POINTER, (ir.IntType(64),))
        frame = builder.call(malloc, (self._size_of(builder, frame_type),), name="task_frame")
        typed = builder.bitcast(frame, frame_type.as_pointer())
        for index, (argument, kind) in enumerate(zip(arguments, kinds, strict=True)):
            field = builder.gep(typed, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)])
            builder.store(self._retain_task_value(argument, kind), field)
        task_new = self._task_runtime(
            "sigil_task_new", POINTER, (BODY.as_pointer(), POINTER, CALLBACK.as_pointer(), CALLBACK.as_pointer())
        )
        return builder.call(task_new, (entry, frame, release_frame, release_result), name="task")

    def _emit_task_factory(
        self: Any,
        factory: ir.Function,
        body: ir.Function,
        kinds: list[SemanticType | None],
        result_type: SemanticType,
    ) -> None:
        """Fill `factory`, which takes the body's arguments and returns the cold Task."""

        def emit(builder: ir.IRBuilder) -> None:
            builder.ret(self._emit_task_new(body, kinds, result_type, list(factory.args)))

        self._with_builder(factory, emit)


__all__ = ["TaskFrameCodegenMixin"]
