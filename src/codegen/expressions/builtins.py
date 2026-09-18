"""Expression lowering mixin."""

from __future__ import annotations


from llvmlite import ir

from src.analyzer.types import (
    ArrayType,
    BYTE,
    INT32,
    CollectionType,
    MapType,
)
from src.parser.schema import ASTNode


class BuiltinsCodegenMixin:
    def _print_runtime(self, suffix: str, param_type: ir.Type) -> ir.Function:
        name = f"sigil_print_{suffix}"
        function = self.module.globals.get(name)
        if function is None:
            function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), [param_type]), name=name)
        return function

    def _emit_builtin_range(self, node) -> ir.Value:
        """Lower range(stop), range(start, stop), or range(start, stop, step).

        Produces an opaque sigil.range struct {i32, i32, i32} on the stack
        and returns a pointer to it. The struct is consumed by the for-loop
        emitter in src/codegen/statements.py, which extracts the fields and
        branches on the sign of step to drive ascending or descending
        iteration.
        """
        int32 = ir.IntType(32)
        range_type = self._range_type
        zero = ir.Constant(int32, 0)
        one = ir.Constant(int32, 1)
        if len(node.children) == 1:
            start = zero
            stop = self._emit_expression(node.children[0], INT32)
            step = one
        elif len(node.children) == 2:
            start = self._emit_expression(node.children[0], INT32)
            stop = self._emit_expression(node.children[1], INT32)
            step = one
        else:
            start = self._emit_expression(node.children[0], INT32)
            stop = self._emit_expression(node.children[1], INT32)
            step = self._emit_expression(node.children[2], INT32)
        slot = self._builder.alloca(range_type, name="range")
        undef = ir.Constant(range_type, None)
        with_start = self._builder.insert_value(undef, start, 0, name="range_start")
        with_both = self._builder.insert_value(with_start, stop, 1, name="range_stop")
        final = self._builder.insert_value(with_both, step, 2, name="range_step")
        self._builder.store(final, slot)
        return slot

    def _emit_builtin_print(self, node: ASTNode) -> ir.Value:
        if not node.children:
            raise self._error("print requires exactly one argument")
        value = self._emit_expression(node.children[0])
        llvm_type = value.type
        if isinstance(llvm_type, ir.IntType):
            width = llvm_type.width
            if width == 1:
                runtime = self._print_runtime("bool", ir.IntType(32))
                value = self._builder.zext(value, ir.IntType(32), name="print_bool")
            elif width == 8:
                runtime = self._print_runtime("i32", ir.IntType(32))
                source_type = self._analysis["node_types"].get(id(node.children[0]))
                extension = "zext" if source_type == BYTE else "sext"
                value = getattr(self._builder, extension)(value, ir.IntType(32), name="print_byte")
            elif width == 32:
                runtime = self._print_runtime("i32", llvm_type)
            elif width == 64:
                runtime = self._print_runtime("i64", llvm_type)
            else:
                raise self._error(f"print does not support integer width {width}")
        elif isinstance(llvm_type, ir.FloatType):
            runtime = self._print_runtime("f32", llvm_type)
        elif isinstance(llvm_type, ir.DoubleType):
            runtime = self._print_runtime("f64", llvm_type)
        elif isinstance(llvm_type, ir.PointerType) and llvm_type.pointee == ir.IntType(8):
            runtime = self._print_runtime("string", llvm_type)
        elif self._is_complex_value(value):
            function_type = ir.FunctionType(ir.VoidType(), [ir.DoubleType(), ir.DoubleType()])
            runtime = self.module.globals.get("sigil_print_complex") or ir.Function(
                self.module, function_type, name="sigil_print_complex"
            )
            loaded = self._builder.load(value, name="print_complex")
            real = self._builder.extract_value(loaded, 0, name="print_complex_real")
            imag = self._builder.extract_value(loaded, 1, name="print_complex_imag")
            result = self._builder.call(runtime, (real, imag), name="print_complex_call")
            self._release_call_temporaries([])
            return result
        else:
            raise self._error(f"print does not support argument type {llvm_type}")
        result = self._builder.call(runtime, (value,), name="print_call")
        self._release_call_temporaries([])
        return result

    def _emit_builtin_len(self, node: ASTNode, llvm_type: ir.Type) -> ir.Value:
        if len(node.children) != 1:
            raise self._error("len requires exactly one argument")
        semantic_type = self._analysis["node_types"].get(id(node.children[0]))
        if isinstance(semantic_type, ArrayType):
            return ir.Constant(ir.IntType(32), semantic_type.length)
        value = self._emit_expression(node.children[0])
        int64 = ir.IntType(64)
        int32 = ir.IntType(32)
        collection_type = self._analysis["node_types"].get(id(node.children[0]))
        if isinstance(collection_type, CollectionType):
            kind = "set" if collection_type.name.startswith("set[") else "list"
            runtime_name = f"sigil_{kind}_len"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(int64, (ir.IntType(8).as_pointer(),)), name=runtime_name
            )
            raw_length = self._builder.call(runtime, (value,), name="collection_length_raw")
            return self._builder.trunc(raw_length, int32, name="collection_length")
        if isinstance(collection_type, MapType):
            runtime = self.module.globals.get("sigil_map_len") or ir.Function(
                self.module, ir.FunctionType(int64, (ir.IntType(8).as_pointer(),)), name="sigil_map_len"
            )
            raw_length = self._builder.call(runtime, (value,), name="collection_length_raw")
            return self._builder.trunc(raw_length, int32, name="collection_length")
        if isinstance(value.type, ir.PointerType) and value.type.pointee == ir.IntType(8):
            function_type = ir.FunctionType(int64, [value.type])
            runtime = self.module.globals.get("strlen") or ir.Function(self.module, function_type, name="strlen")
            raw_length = self._builder.call(runtime, (value,), name="strlen_call")
            return self._builder.trunc(raw_length, int32, name="string_length")
        raise self._error(f"len does not support argument type {value.type}")

    def _emit_builtin_abs(self, node: ASTNode) -> ir.Value:
        if len(node.children) != 1:
            raise self._error("abs requires exactly one argument")
        value = self._emit_expression(node.children[0])
        llvm_type = value.type
        if isinstance(llvm_type, ir.IntType):
            width = llvm_type.width
            if width not in {8, 32, 64}:
                raise self._error(f"abs does not support integer width {width}")
            minimum = ir.Constant(llvm_type, -(2 ** (width - 1)))
            is_minimum = self._builder.icmp_signed("==", value, minimum, name="abs_int_minimum")
            trap_block = self._builder.function.append_basic_block("trap_abs_minimum")
            continue_block = self._builder.function.append_basic_block("after_abs_minimum")
            self._builder.cbranch(is_minimum, trap_block, continue_block)
            trap_builder = ir.IRBuilder(trap_block)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            trap_builder.call(trap, ())
            trap_builder.unreachable()
            self._builder.position_at_end(continue_block)
            intrinsic_name = f"llvm.abs.i{width}"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module,
                ir.FunctionType(llvm_type, [llvm_type, ir.IntType(1)]),
                name=intrinsic_name,
            )
            return self._builder.call(intrinsic, (value, ir.Constant(ir.IntType(1), 0)), name="abs")
        if isinstance(llvm_type, ir.FloatType):
            intrinsic_name = "llvm.fabs.f32"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (value,), name="abs")
        if isinstance(llvm_type, ir.DoubleType):
            intrinsic_name = "llvm.fabs.f64"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (value,), name="abs")
        raise self._error(f"abs does not support argument type {llvm_type}")

    def _emit_builtin_minmax(self, node: ASTNode, *, take_min: bool) -> ir.Value:
        if len(node.children) != 2:
            raise self._error("min/max require exactly two arguments")
        left = self._emit_expression(node.children[0])
        right = self._emit_expression(node.children[1])
        if left.type != right.type:
            raise self._error("min/max arguments must share a type")
        llvm_type = left.type
        predicate = "<" if take_min else ">"
        if isinstance(llvm_type, ir.IntType):
            cmp = self._builder.icmp_signed(predicate, left, right, name="cmp")
            return self._builder.select(cmp, left, right, name="minmax")
        if isinstance(llvm_type, ir.FloatType):
            intrinsic_name = ("llvm.minnum" if take_min else "llvm.maxnum") + ".f32"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type, llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (left, right), name="minmax")
        if isinstance(llvm_type, ir.DoubleType):
            intrinsic_name = ("llvm.minnum" if take_min else "llvm.maxnum") + ".f64"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type, llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (left, right), name="minmax")
        raise self._error(f"min/max do not support argument type {llvm_type}")
