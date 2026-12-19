"""Generator lowering: a body that runs on a fiber behind an Iterator.

A generator `fn g(args) -> Iterator[T]` becomes four functions:

- `g` keeps its signature. It copies its arguments into a heap frame, taking a
  reference to each, and returns `sigil_generator_new(entry, release, frame)`.
- `g.generator` is the body, compiled like a function returning
  `Result[None, PipelineError]` that borrows its arguments. `yield` hands an
  owned value to the pull and suspends; when the generator is released instead
  of pulled again, `yield` takes the path of a bare `return`, which runs the
  pending cleanup. An `Err` ends the generator with a sticky pipeline error.
- `g.generator.entry` calls the body with the frame's arguments on the fiber.
- `g.generator.release` drops the frame's references.
"""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.generators import GENERATOR_BODY_RESULT
from src.analyzer.types import (
    BOOL,
    INT32,
    INT64,
    ArrayType,
    IteratorType,
    OptionType,
    ResultType,
    SemanticType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType

# The closure environment that every function value receives first.
ENVIRONMENT = "environment"


class GeneratorCodegenMixin:
    def _generator_element(self: Any, node: ASTNode, substitutions: dict | None) -> SemanticType | None:
        element = node.metadata.get("generator_element")
        return None if element is None else self._substitute_type(element, substitutions or {})

    def _generator_body(self: Any, public: ir.Function, element: SemanticType) -> ir.Function:
        """Declare the body of a generator: the public arguments, a Result return."""
        body_type = ir.FunctionType(self._llvm_type(GENERATOR_BODY_RESULT), public.function_type.args)
        body = ir.Function(self.module, body_type, name=f"{public.name}.generator")
        if not hasattr(self, "_generator_bodies"):
            self._generator_bodies = {}
        self._generator_bodies[body.name] = element
        return body

    def _in_generator_body(self: Any) -> bool:
        return self._builder.function.name in getattr(self, "_generator_bodies", {})

    def _generator_finished(self: Any) -> ir.Value:
        """The Ok(None) a generator body returns when it ends normally."""
        result = ir.Constant(self._llvm_type(GENERATOR_BODY_RESULT), None)
        return self._builder.insert_value(result, ir.Constant(ir.IntType(8), 1), 0)

    def _emit_generator_return(self: Any, token: object, function_name: str) -> None:
        self._emit_function_block([ASTNode(ASTType.RETURN_STATEMENT, token=token)], function_name)

    def _finish_generator(
        self: Any,
        public: ir.Function,
        body: ir.Function,
        argument_types: list[Any],
        *,
        emitted_return: bool,
        token: object,
        function_name: str,
    ) -> None:
        """Close the body after its last statement, then emit the functions that run it."""
        if not emitted_return:
            self._emit_generator_return(token, function_name)
        element = self._generator_bodies[body.name]
        saved_builder = self._builder
        try:
            self._emit_generator_functions(public, body, argument_types, element)
        finally:
            self._builder = saved_builder

    def _emit_generator_functions(self: Any, public, body, argument_types, element) -> None:
        pointer = ir.IntType(8).as_pointer()
        callback_type = ir.FunctionType(ir.VoidType(), (pointer,))
        frame_type = ir.LiteralStructType([argument.type for argument in public.args])

        def frame_values(frame_argument: ir.Value) -> list[ir.Value]:
            frame = self._builder.bitcast(frame_argument, frame_type.as_pointer())
            return [
                self._builder.load(
                    self._builder.gep(frame, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)])
                )
                for index in range(len(public.args))
            ]

        entry = ir.Function(self.module, callback_type, name=f"{public.name}.generator.entry")
        self._builder = ir.IRBuilder(entry.append_basic_block("entry"))
        result = self._builder.call(body, frame_values(entry.args[0]))
        failed = self._builder.icmp_unsigned(
            "==", self._builder.extract_value(result, 0), ir.Constant(ir.IntType(8), 0)
        )
        with self._builder.if_then(failed):
            error = self._builder.bitcast(self._builder.extract_value(result, 2), pointer)
            self._builder.call(self._generator_runtime("sigil_generator_fail", ir.VoidType(), (pointer,)), (error,))
        self._builder.ret_void()

        release = ir.Function(self.module, callback_type, name=f"{public.name}.generator.release")
        self._builder = ir.IRBuilder(release.append_basic_block("entry"))
        for value, semantic_type in zip(frame_values(release.args[0]), argument_types, strict=True):
            if semantic_type == ENVIRONMENT:
                closure_release = self._generator_runtime("sigil_closure_release", ir.VoidType(), (pointer,))
                self._builder.call(closure_release, (self._builder.bitcast(value, pointer),))
            elif self._type_ops_contains_complex(semantic_type):
                self._release_typeops_value(value, semantic_type)
            else:
                self._release_managed(value, semantic_type)
        self._builder.call(self._generator_runtime("free", ir.VoidType(), (pointer,)), (release.args[0],))
        self._builder.ret_void()

        self._builder = ir.IRBuilder(public.append_basic_block("entry"))
        size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(frame_type.as_pointer(), None), [ir.Constant(ir.IntType(32), 1)]),
            ir.IntType(64),
        )
        frame = self._builder.call(self._generator_runtime("malloc", pointer, (ir.IntType(64),)), (size,))
        typed_frame = self._builder.bitcast(frame, frame_type.as_pointer())
        for index, (value, semantic_type) in enumerate(zip(public.args, argument_types, strict=True)):
            if semantic_type == ENVIRONMENT:
                closure_retain = self._generator_runtime("sigil_closure_retain", ir.VoidType(), (pointer,))
                self._builder.call(closure_retain, (self._builder.bitcast(value, pointer),))
            elif self._type_ops_contains_complex(semantic_type):
                value = self._acquire_value(value, semantic_type)
            else:
                self._retain_managed(value, semantic_type)
            slot = self._builder.gep(typed_frame, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)])
            self._builder.store(value, slot)
        generator_new = self._generator_runtime("sigil_generator_new", pointer, (pointer, pointer, pointer, pointer))
        iterator = self._builder.call(
            generator_new,
            (
                self._builder.bitcast(entry, pointer),
                self._builder.bitcast(release, pointer),
                frame,
                self._void_pointer(self._type_ops_descriptor(element, allow_complex=True)),
            ),
        )
        self._builder.ret(self._builder.bitcast(iterator, public.function_type.return_type))

    def _generator_runtime(self: Any, name: str, returns: ir.Type, parameters: tuple) -> ir.Function:
        return self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(returns, parameters), name=name
        )

    def _emit_yield(self: Any, node: ASTNode, function_name: str) -> None:
        element = self._generator_bodies[self._builder.function.name]
        expression = node.children[0]
        expected = (
            element
            if expression.type == ASTType.MATCH_EXPRESSION
            or element == BOOL
            or isinstance(element, (ArrayType, OptionType, ResultType, UnionType))
            or self._protocol_value_type(element)
            else None
        )
        value = self._emit_expression(expression, expected)
        value = self._widen_scalar(expression, value, element)
        value = self._upcast_class(value, element)
        value = self._own_expression_result(expression, value, element)
        slot = self._entry_alloca(self._llvm_type(element), "yielded")
        self._builder.store(value, slot)
        self._drain_expression_temporaries()
        pointer = ir.IntType(8).as_pointer()
        released = self._builder.call(
            self._generator_runtime("sigil_generator_yield", ir.IntType(8), (pointer,)), (self._void_pointer(slot),)
        )
        release_block = self._builder.function.append_basic_block("generator_released")
        resume_block = self._builder.function.append_basic_block("generator_resumed")
        self._builder.cbranch(
            self._builder.icmp_unsigned("!=", released, ir.Constant(ir.IntType(8), 0)), release_block, resume_block
        )
        self._builder.position_at_end(release_block)
        self._emit_generator_return(node.token, function_name)
        self._builder.position_at_end(resume_block)

    def _generator_cursor(self: Any, source: ASTNode, element: SemanticType) -> ASTNode:
        """Return `iter(source)`, kept on the source node so that its id stays unique.

        A `for` over a collection in a generator pulls this checked cursor because the
        consumer runs between pulls and may change the collection. The type is written on
        every emission: each specialization of a generic generator has its own element.
        """
        cursor = source.metadata.get("generator_cursor_node")
        if cursor is None:
            cursor = ASTNode(ASTType.CALL_EXPRESSION, "iter", [source], source.token)
            cursor.metadata["is_builtin_call"] = True
            source.metadata["generator_cursor_node"] = cursor
        self._analysis["node_types"][self._keep_synthetic_node(cursor)] = IteratorType(element)
        return cursor

    def _iterator_loop_index(self: Any, node: ASTNode, index: ir.Value) -> tuple[ir.Value, SemanticType]:
        """Return the index binding of a two-binding iterator loop and its type.

        A generator loop over a collection keeps the int32 index of the direct collection loop.
        """
        if node.metadata.get("generator_cursor"):
            return self._builder.trunc(index, ir.IntType(32)), INT32
        return index, INT64

    def _emit_yield_from(self: Any, node: ASTNode, function_name: str) -> bool:
        """Lower `yield from source` as `for value in iter(source): yield value`."""
        loop = node.metadata.get("yield_from_codegen_loop")
        if loop is None:
            source = node.children[0]
            element = node.metadata["yield_from_element"]
            iterable = (
                source
                if isinstance(self._analysis["node_types"].get(id(source)), IteratorType)
                else self._generator_cursor(source, element)
            )
            # Not an identifier, so no source name can clash; the position keeps the IR reproducible.
            name = f"yield from {node.token.line}:{node.token.column}"
            binding = ASTNode(ASTType.IDENTIFIER, name, token=node.token)
            value = ASTNode(ASTType.IDENTIFIER, name, token=node.token)
            self._analysis["node_types"][self._keep_synthetic_node(value)] = element
            delegated = ASTNode(ASTType.YIELD_STATEMENT, children=[value], token=node.token)
            loop = ASTNode(ASTType.FOR_STATEMENT, [binding], [binding, iterable, delegated], node.token)
            node.metadata["yield_from_codegen_loop"] = loop
        return self._emit_for(loop, function_name)


__all__ = ["ENVIRONMENT", "GeneratorCodegenMixin"]
