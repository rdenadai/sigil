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

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    BYTE,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    STRING,
    SemanticType,
)
from src.parser.schema import ASTNode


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
        to the continuation block; otherwise call sigil_assert_fail with a
        fixed message and trap. Mirrors the runtime contract of
        sigil_assert_fail in src/runtime/print.c.
        """
        condition = self._emit_expression(node.children[0])
        function_type = ir.FunctionType(ir.VoidType(), [ir.IntType(8).as_pointer()])
        runtime = self.module.globals.get("sigil_assert_fail") or ir.Function(
            self.module, function_type, name="sigil_assert_fail"
        )
        message = self._emit_string("condition is false")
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

    def _emit_cast_expression(self, node: ASTNode) -> ir.Value:
        target_type: SemanticType | None = self._analysis["node_types"].get(id(node))
        source_value = self._emit_expression(node.children[0])
        return self._lower_cast(target_type, source_value, node)

    def _lower_cast(self, target_type: SemanticType | None, source: ir.Value, node: ASTNode) -> ir.Value:
        if target_type is None:
            raise self._error("cast expression has no resolved target type")
        if target_type == BOOL:
            return self._cast_to_bool(source)
        if target_type == STRING:
            return self._cast_to_string(source, node)
        if target_type == COMPLEX:
            return self._cast_to_complex(node, source)
        if target_type in (BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64):
            return self._cast_numeric(target_type, source, node)
        raise self._error(f"cast codegen does not support target type {target_type}")

    def _cast_to_complex(self, node: ASTNode, source: ir.Value | None = None) -> ir.Value:
        complex_type = self._complex_type
        slot = self._builder.alloca(complex_type, name="c_tmp")
        if node is not None and len(node.children) >= 2:
            real = self._emit_expression(node.children[0], FLOAT64)
            imag = self._emit_expression(node.children[1], FLOAT64)
        elif source is not None:
            real = self._builder.extract_value(source, 0, name="complex_real")
            imag = self._builder.extract_value(source, 1, name="complex_imag")
        else:
            raise self._error("complex cast requires two arguments")
        value = ir.Constant(complex_type, None)
        value = self._builder.insert_value(value, real, 0, name="complex_real")
        value = self._builder.insert_value(value, imag, 1, name="complex_imag")
        self._builder.store(value, slot)
        return slot

    def _cast_numeric(self, target_type: SemanticType, source: ir.Value, node: ASTNode) -> ir.Value:
        if source.type == ir.IntType(1) and target_type in (BYTE, INT8, INT32, INT64):
            return self._builder.zext(source, _CAST_TO_LLVM_TYPE[target_type], name="cast_zext")
        if isinstance(source.type, ir.IntType) and target_type in (BYTE, INT8, INT32, INT64):
            return self._cast_int_to_int(target_type, source, node)
        if isinstance(source.type, ir.FloatType) and target_type in (BYTE, INT8, INT32, INT64):
            return self._builder.fptosi(source, _CAST_TO_LLVM_TYPE[target_type], name="cast_fptosi")
        if isinstance(source.type, ir.DoubleType) and target_type in (BYTE, INT8, INT32, INT64):
            return self._builder.fptosi(source, _CAST_TO_LLVM_TYPE[target_type], name="cast_fptosi")
        if isinstance(source.type, (ir.FloatType, ir.DoubleType)) and target_type in (FLOAT32, FLOAT64):
            return self._cast_float_to_float(target_type, source)
        if isinstance(source.type, ir.IntType) and target_type == FLOAT32:
            return self._builder.sitofp(source, ir.FloatType(), name="cast_sitofp")
        if isinstance(source.type, ir.IntType) and target_type == FLOAT64:
            return self._builder.sitofp(source, ir.DoubleType(), name="cast_sitofp")
        if source.type == ir.IntType(8).as_pointer() and target_type in (BYTE, INT8, INT32, INT64):
            return self._cast_string_to_int(target_type, source, node)
        if source.type == ir.IntType(8).as_pointer() and target_type in (FLOAT32, FLOAT64):
            return self._cast_string_to_float(target_type, source, node)
        raise self._error(f"cannot cast {source.type} to {target_type}")

    def _cast_int_to_int(self, target_type: SemanticType, source: ir.Value, node: ASTNode) -> ir.Value:
        target_llvm_type = _CAST_TO_LLVM_TYPE[target_type]
        source_width = source.type.width
        target_width = target_llvm_type.width
        if source_width == target_width:
            return source
        if source_width < target_width:
            if target_type in (BYTE, INT8):
                return source
            return self._builder.sext(source, target_llvm_type, name="cast_sext")
        return self._builder.trunc(source, target_llvm_type, name="cast_trunc")

    def _cast_float_to_float(self, target_type: SemanticType, source: ir.Value) -> ir.Value:
        if isinstance(source.type, ir.FloatType) and target_type == FLOAT64:
            return self._builder.fpext(source, ir.DoubleType(), name="cast_fpext")
        if isinstance(source.type, ir.DoubleType) and target_type == FLOAT32:
            return self._builder.fptrunc(source, ir.FloatType(), name="cast_fptrunc")
        return source

    def _cast_string_to_int(self, target_type: SemanticType, source: ir.Value, node: ASTNode) -> ir.Value:
        runtime_name = "sigil_parse_i64_value" if target_type == INT64 else "sigil_parse_i32_value"
        result_type = _CAST_TO_LLVM_TYPE[target_type]
        function_type = ir.FunctionType(result_type, [source.type])
        runtime = self.module.globals.get(runtime_name) or ir.Function(self.module, function_type, name=runtime_name)
        return self._builder.call(runtime, (source,), name="cast_int_value")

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
        if source.type == ir.IntType(8).as_pointer():
            return source
        if source.type == ir.IntType(1):
            runtime_name = "sigil_format_bool"
            function_type = ir.FunctionType(ir.IntType(8).as_pointer(), [ir.IntType(32)])
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, function_type, name=runtime_name
            )
            zero_or_one = self._builder.zext(source, ir.IntType(32), name="bool_as_int")
            return self._builder.call(runtime, (zero_or_one,), name="cast_string")
        if isinstance(source.type, ir.IntType):
            runtime_name = "sigil_format_i32" if source.type.width <= 32 else "sigil_format_i64"
            function_type = ir.FunctionType(ir.IntType(8).as_pointer(), [source.type])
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
