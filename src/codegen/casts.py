"""Cast and input builtin lowering mixin.

Dispatches CAST_EXPRESSION nodes (produced by `int(x)`, `float(x)`,
`string(x)`, `bool(x)`, `int8/32/64(x)`, `float32/64(x)`, `byte(x)`,
`complex(x)`) to either pure-LLVM conversions for numeric primitives
or to runtime helpers in src/runtime/cast.c for the cases that need
parsing or formatting.

Also lowers the `input()` builtin: a single call to sigil_input_line,
which returns a heap-allocated null-terminated string.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    STRING,
    CollectionType,
    CStringType,
    JunctionType,
    SemanticType,
    TupleType,
)
from src.parser.schema import ASTNode

if TYPE_CHECKING:
    from src.codegen import CodeGenerator


_CAST_TO_LLVM_TYPE = {
    BYTE: ir.IntType(8),
    INT8: ir.IntType(8),
    INT32: ir.IntType(32),
    INT64: ir.IntType(64),
    FLOAT32: ir.FloatType(),
    FLOAT64: ir.DoubleType(),
}


class CastCodegenMixin:
    def _emit_builtin_input(self) -> ir.Value:
        function_type = ir.FunctionType(ir.IntType(8).as_pointer(), ())
        runtime = self.module.globals.get("sigil_input_line") or ir.Function(
            self.module, function_type, name="sigil_input_line"
        )
        return self._builder.call(runtime, (), name="input_call")

    def _emit_assert(self, node) -> None:
        """Lower an `assert condition` statement.

        Emits a conditional branch: if the condition is true, fall through
        to the continuation block; otherwise call sigil_assert_fail with the
        assertion's source text and location, and trap. Mirrors the runtime contract of
        sigil_assert_fail in src/runtime/print.c.
        """
        if "contract" in node.metadata:
            self._emit_contract_check(node)  # type: ignore[attr-defined]
            return
        condition = self._emit_expression(node.children[0], BOOL)
        function_type = ir.FunctionType(ir.VoidType(), [ir.IntType(8).as_pointer()])
        runtime = self.module.globals.get("sigil_assert_fail") or ir.Function(
            self.module, function_type, name="sigil_assert_fail"
        )
        message = self._assertion_message(node, "condition is false")  # type: ignore[attr-defined]
        fail_block = self._builder.function.append_basic_block("assert_fail")
        continue_block = self._builder.function.append_basic_block("assert_continue")
        self._builder.cbranch(condition, continue_block, fail_block)
        self._builder.position_at_end(fail_block)
        self._builder.call(runtime, (message,), name="assert_call")
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(continue_block)

    def _emit_cast_expression(self: CodeGenerator, node: ASTNode) -> ir.Value:  # type: ignore[misc]
        target_type: SemanticType | None = self._analysis["node_types"].get(id(node))
        if node.metadata.get("implicit_conversion"):
            source_type = self._node_semantic_type(node.children[0])
            if source_type is None or target_type is None:
                raise self._error("argument coercion has no resolved type")
            if self._type_substitutions:
                source_type = self._substitute_type(source_type, self._type_substitutions)
                target_type = self._substitute_type(target_type, self._type_substitutions)
            operand = node.children[0]
            if target_type == BOOL and isinstance(source_type, JunctionType):
                return self._emit_expression(operand, BOOL)
            source = self._emit_expression(operand, source_type)
            if isinstance(source_type, TupleType) and isinstance(target_type, CollectionType):
                # A `for` loop reads a variadic tuple as the frozen list that holds it.
                if self._junction_expression_is_borrowed(operand):
                    self._retain_managed(source, source_type)
                return self._mark_owned_typeops_result(node, source)
            value = self._prepare_destructuring_assignment_value(source, source_type, target_type)
            if not self._junction_expression_is_borrowed(operand) or self._member_access_returns_call(operand):
                if self._is_raw_typeops_literal(operand):
                    self._release_raw_typeops_argument(operand, source, source_type)
                elif operand.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(source, source_type)
                else:
                    self._release_managed(source, source_type)
            return self._mark_owned_typeops_result(node, value)
        if target_type == COMPLEX:
            return self._cast_to_complex(node)
        operand = node.children[0]
        if target_type == STRING and self._needs_text(operand):
            return self._emit_text_cast(node)
        source_value = self._emit_expression(operand)
        result = self._lower_cast(target_type, source_value, node)
        node.metadata.pop("owned_typeops_result", None)
        if self._node_semantic_type(operand) != STRING:
            return result
        borrowed = self._junction_expression_is_borrowed(operand)
        if target_type != STRING:
            if not borrowed:
                self._release_expression_temporary(source_value, STRING)
            return result
        # The conversion returns its operand, so the result must own a reference like every other cast.
        if borrowed:
            self._retain_managed(result, STRING)
            self._track_expression_temporary(result, STRING)
        if borrowed or operand.metadata.get("owned_typeops_result"):
            node.metadata["owned_typeops_result"] = True
        return result

    def _lower_cast(self, target_type: SemanticType | None, source: ir.Value, node: ASTNode) -> ir.Value:
        if target_type is None:
            raise self._error("cast expression has no resolved target type")
        if target_type == BOOL:
            return self._cast_to_bool(source)
        if target_type == STRING:
            return self._cast_to_string(source, node)
        if target_type == CHAR:
            if self._node_semantic_type(node.children[0]) == CHAR:  # type: ignore[attr-defined]
                return source
            runtime = self.module.globals.get("sigil_string_to_scalar") or ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(32).as_pointer())),
                name="sigil_string_to_scalar",
            )
            output = self._builder.alloca(ir.IntType(32), name="string_as_char")
            valid = self._builder.call(runtime, (source, output), name="string_char_valid")
            valid = self._builder.icmp_unsigned("!=", valid, ir.Constant(ir.IntType(8), 0), name="string_char_is_valid")
            invalid_block = self._builder.function.append_basic_block("invalid_string_char")
            continue_block = self._builder.function.append_basic_block("after_string_char")
            self._builder.cbranch(valid, continue_block, invalid_block)
            invalid_builder = ir.IRBuilder(invalid_block)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            invalid_builder.call(trap, ())
            invalid_builder.unreachable()
            self._builder.position_at_end(continue_block)
            return self._builder.load(output)
        if target_type in (BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64):
            return self._cast_numeric(target_type, source, node)
        raise self._error(f"cast codegen does not support target type {target_type}")

    def _cast_to_complex(self, node: ASTNode) -> ir.Value:
        complex_type = self._complex_type
        slot = self._entry_alloca(complex_type, "c_tmp")
        real = self._cast_complex_component(node.children[0])
        imag = self._cast_complex_component(node.children[1])
        value = ir.Constant(complex_type, None)
        value = self._builder.insert_value(value, real, 0, name="complex_real")
        value = self._builder.insert_value(value, imag, 1, name="complex_imag")
        self._builder.store(value, slot)
        return slot

    def _cast_complex_component(self, node: ASTNode) -> ir.Value:
        source = self._emit_expression(node)
        source_type = self._analysis["node_types"].get(id(node))
        if isinstance(source.type, ir.IntType):
            conversion = "uitofp" if source_type == BYTE else "sitofp"
            return getattr(self._builder, conversion)(source, ir.DoubleType(), name="complex_component")
        if isinstance(source.type, ir.FloatType):
            return self._builder.fpext(source, ir.DoubleType(), name="complex_component")
        if isinstance(source.type, ir.DoubleType):
            return source
        raise self._error(f"complex component must be numeric, got {source.type}")

    def _cast_numeric(self, target_type: SemanticType, source: ir.Value, node: ASTNode) -> ir.Value:
        if source.type == ir.IntType(1) and target_type in (BYTE, INT8, INT32, INT64):
            return self._builder.zext(source, _CAST_TO_LLVM_TYPE[target_type], name="cast_zext")
        if isinstance(source.type, ir.IntType) and target_type in (BYTE, INT8, INT32, INT64):
            return self._cast_int_to_int(target_type, source, node)
        if isinstance(source.type, ir.FloatType) and target_type in (BYTE, INT8, INT32, INT64):
            self._guard_float_to_int(target_type, source)
            conversion = "fptoui" if target_type == BYTE else "fptosi"
            return getattr(self._builder, conversion)(
                source, _CAST_TO_LLVM_TYPE[target_type], name=f"cast_{conversion}"
            )
        if isinstance(source.type, ir.DoubleType) and target_type in (BYTE, INT8, INT32, INT64):
            self._guard_float_to_int(target_type, source)
            conversion = "fptoui" if target_type == BYTE else "fptosi"
            return getattr(self._builder, conversion)(
                source, _CAST_TO_LLVM_TYPE[target_type], name=f"cast_{conversion}"
            )
        if isinstance(source.type, (ir.FloatType, ir.DoubleType)) and target_type in (FLOAT32, FLOAT64):
            return self._cast_float_to_float(target_type, source)
        if isinstance(source.type, ir.IntType) and target_type == FLOAT32:
            conversion = "uitofp" if self._analysis["node_types"].get(id(node.children[0])) == BYTE else "sitofp"
            return getattr(self._builder, conversion)(source, ir.FloatType(), name="cast_int_to_float")
        if isinstance(source.type, ir.IntType) and target_type == FLOAT64:
            conversion = "uitofp" if self._analysis["node_types"].get(id(node.children[0])) == BYTE else "sitofp"
            return getattr(self._builder, conversion)(source, ir.DoubleType(), name="cast_int_to_float")
        if source.type == ir.IntType(8).as_pointer() and target_type in (BYTE, INT8, INT32, INT64):
            return self._cast_string_to_int(target_type, source, node)
        if source.type == ir.IntType(8).as_pointer() and target_type in (FLOAT32, FLOAT64):
            return self._cast_string_to_float(target_type, source, node)
        raise self._error(f"cannot cast {source.type} to {target_type}")

    def _guard_float_to_int(self, target_type: SemanticType, source: ir.Value) -> None:
        limits = {
            BYTE: (0, 256),
            INT8: (-128, 128),
            INT32: (-(2**31), 2**31),
            INT64: (-(2**63), 2**63),
        }
        lower, upper = limits[target_type]
        lower_value = ir.Constant(source.type, float(lower))
        upper_value = ir.Constant(source.type, float(upper))
        is_nan = self._builder.fcmp_unordered("uno", source, source, name="cast_nan")
        below = self._builder.fcmp_ordered("<", source, lower_value, name="cast_below_min")
        above = self._builder.fcmp_ordered(">=", source, upper_value, name="cast_at_max_plus_one")
        invalid = self._builder.or_(is_nan, self._builder.or_(below, above), name="cast_invalid_float")
        trap_block = self._builder.function.append_basic_block("trap_invalid_float_cast")
        continue_block = self._builder.function.append_basic_block("after_float_cast_guard")
        self._builder.cbranch(invalid, trap_block, continue_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()
        self._builder.position_at_end(continue_block)

    def _cast_int_to_int(self, target_type: SemanticType, source: ir.Value, node: ASTNode) -> ir.Value:
        target_llvm_type = _CAST_TO_LLVM_TYPE[target_type]
        source_width = source.type.width
        target_width = target_llvm_type.width
        source_type = self._analysis["node_types"].get(id(node.children[0]))
        if target_type == BYTE and source_type != BYTE:
            self._guard_int_to_byte(source)
        if source_width == target_width:
            return source
        if source_width < target_width:
            if source_type == BYTE:
                return self._builder.zext(source, target_llvm_type, name="cast_zext")
            if target_type in (BYTE, INT8):
                return source
            return self._builder.sext(source, target_llvm_type, name="cast_sext")
        return self._builder.trunc(source, target_llvm_type, name="cast_trunc")

    def _guard_int_to_byte(self, source: ir.Value) -> None:
        below = self._builder.icmp_signed("<", source, ir.Constant(source.type, 0), name="cast_invalid_int")
        invalid = below
        if source.type.width > 8:
            above = self._builder.icmp_signed(">=", source, ir.Constant(source.type, 256), name="cast_byte_at_max")
            invalid = self._builder.or_(below, above, name="cast_invalid_int")
        trap_block = self._builder.function.append_basic_block("trap_invalid_byte_cast")
        continue_block = self._builder.function.append_basic_block("after_byte_cast_guard")
        self._builder.cbranch(invalid, trap_block, continue_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()
        self._builder.position_at_end(continue_block)

    def _cast_float_to_float(self, target_type: SemanticType, source: ir.Value) -> ir.Value:
        if isinstance(source.type, ir.FloatType) and target_type == FLOAT64:
            return self._builder.fpext(source, ir.DoubleType(), name="cast_fpext")
        if isinstance(source.type, ir.DoubleType) and target_type == FLOAT32:
            return self._builder.fptrunc(source, ir.FloatType(), name="cast_fptrunc")
        return source

    def _cast_string_to_int(self, target_type: SemanticType, source: ir.Value, node: ASTNode) -> ir.Value:
        runtime_name = "sigil_parse_i64_value" if target_type == INT64 else "sigil_parse_i32_value"
        result_type = ir.IntType(64) if target_type == INT64 else ir.IntType(32)
        function_type = ir.FunctionType(result_type, [source.type])
        runtime = self.module.globals.get(runtime_name) or ir.Function(self.module, function_type, name=runtime_name)
        parsed = self._builder.call(runtime, (source,), name="cast_int_value")
        if target_type in (BYTE, INT8):
            self._guard_parsed_int(target_type, parsed)
        return (
            parsed if target_type == INT64 or target_type == INT32 else self._cast_int_to_int(target_type, parsed, node)
        )

    def _guard_parsed_int(self, target_type: SemanticType, value: ir.Value) -> None:
        lower, upper = (0, 256) if target_type == BYTE else (-128, 128)
        below = self._builder.icmp_signed("<", value, ir.Constant(value.type, lower), name="cast_int_below_min")
        above = self._builder.icmp_signed(">=", value, ir.Constant(value.type, upper), name="cast_int_at_max")
        invalid = self._builder.or_(below, above, name="cast_invalid_int")
        trap_block = self._builder.function.append_basic_block("trap_invalid_int_cast")
        continue_block = self._builder.function.append_basic_block("after_int_cast_guard")
        self._builder.cbranch(invalid, trap_block, continue_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()
        self._builder.position_at_end(continue_block)

    def _cast_string_to_float(self, target_type: SemanticType, source: ir.Value, node: ASTNode) -> ir.Value:
        runtime_name = "sigil_parse_f32_value" if target_type == FLOAT32 else "sigil_parse_f64_value"
        result_type = ir.FloatType() if target_type == FLOAT32 else ir.DoubleType()
        function_type = ir.FunctionType(result_type, [source.type])
        runtime = self.module.globals.get(runtime_name) or ir.Function(self.module, function_type, name=runtime_name)
        return self._builder.call(runtime, (source,), name="cast_float_value")

    def _cast_to_bool(self, source: ir.Value) -> ir.Value:
        if source.type == ir.IntType(1):
            return source
        if isinstance(source.type, (ir.IntType,)):
            return self._builder.icmp_signed("!=", source, ir.Constant(source.type, 0), name="cast_bool")
        if isinstance(source.type, (ir.FloatType, ir.DoubleType)):
            return self._builder.fcmp_ordered("!=", source, ir.Constant(source.type, 0.0), name="cast_bool")
        if source.type == ir.IntType(8).as_pointer():
            runtime_name = "sigil_parse_bool_value"
            function_type = ir.FunctionType(ir.IntType(32), [source.type])
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, function_type, name=runtime_name
            )
            raw = self._builder.call(runtime, (source,), name="cast_bool_parse")
            return self._builder.icmp_unsigned("!=", raw, ir.Constant(ir.IntType(32), 0), name="cast_bool")
        raise self._error(f"cannot cast {source.type} to bool")

    def _cast_to_string(self, source: ir.Value, node: ASTNode) -> ir.Value:
        if isinstance(self._analysis["node_types"].get(id(node.children[0])), CStringType):  # type: ignore[attr-defined]
            # Copies the C bytes into a new string; a null cstring traps.
            pointer = ir.IntType(8).as_pointer()
            runtime = self._runtime_function("sigil_ffi_string", pointer, pointer)  # type: ignore[attr-defined]
            return self._builder.call(runtime, (source,), name="cstring_as_string")  # type: ignore[attr-defined]
        if source.type == ir.IntType(8).as_pointer():
            return source
        if self._analysis["node_types"].get(id(node.children[0])) == CHAR:
            runtime = self.module.globals.get("sigil_string_from_scalar") or ir.Function(
                self.module,
                ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(32),)),
                name="sigil_string_from_scalar",
            )
            return self._builder.call(runtime, (source,), name="char_as_string")
        if source.type == ir.IntType(1):
            runtime_name = "sigil_format_bool"
            function_type = ir.FunctionType(ir.IntType(8).as_pointer(), [ir.IntType(32)])
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, function_type, name=runtime_name
            )
            zero_or_one = self._builder.zext(source, ir.IntType(32), name="bool_as_int")
            return self._builder.call(runtime, (zero_or_one,), name="cast_string")
        if isinstance(source.type, ir.IntType):
            if source.type.width <= 32:
                runtime_name = "sigil_format_i32"
                if source.type.width < 32:
                    source_type = self._analysis["node_types"].get(id(node.children[0]))
                    extension = "zext" if source_type == BYTE else "sext"
                    source = getattr(self._builder, extension)(source, ir.IntType(32), name="cast_int_as_i32")
                argument_type = ir.IntType(32)
            else:
                runtime_name = "sigil_format_i64"
                argument_type = source.type
            function_type = ir.FunctionType(ir.IntType(8).as_pointer(), [argument_type])
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, function_type, name=runtime_name
            )
            return self._builder.call(runtime, (source,), name="cast_string")
        if isinstance(source.type, (ir.FloatType, ir.DoubleType)):
            runtime_name = "sigil_format_f32" if isinstance(source.type, ir.FloatType) else "sigil_format_f64"
            function_type = ir.FunctionType(ir.IntType(8).as_pointer(), [source.type])
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, function_type, name=runtime_name
            )
            return self._builder.call(runtime, (source,), name="cast_string")
        raise self._error(f"cannot cast {source.type} to string")
