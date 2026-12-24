"""Lowering of the abs, min, and max builtins."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import BYTE
from src.codegen.expressions.comparisons import compare_order
from src.codegen.typeops.ordering import orders_by_call
from src.parser.schema import ASTNode


class NumericBuiltinsCodegenMixin:
    def _emit_builtin_abs(self, node: ASTNode) -> ir.Value:
        if len(node.children) != 1:
            raise self._error("abs requires exactly one argument")
        value = self._emit_expression(node.children[0])
        if self._node_semantic_type(node.children[0]) == BYTE:  # type: ignore[attr-defined]
            return value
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
        spread_arguments = node.metadata.get("builtin_spread_arguments")
        if spread_arguments is not None:
            arguments = spread_arguments
            values, temporaries = self._emit_call_arguments(  # type: ignore[attr-defined]
                node.children,
                arguments,
                argument_types=tuple(self._node_semantic_type(item) for item in arguments),
                source_indices=list(range(len(arguments))),
            )
            left, right = values
            kind = self._operand_kind(arguments[0])  # type: ignore[attr-defined]
            if orders_by_call(kind) and self._is_counted(kind):  # type: ignore[attr-defined]
                for value in values:
                    self._retain_managed(value, kind)  # type: ignore[attr-defined]
            self._release_call_temporaries(temporaries)
        elif len(node.children) != 2:
            raise self._error("min/max require exactly two arguments")
        else:
            arguments = node.children
            kind = self._operand_kind(arguments[0])  # type: ignore[attr-defined]
            left, right = (self._emit_compared_operand(argument) for argument in arguments)  # type: ignore[attr-defined]
            for value in (left, right):
                self._forget_expression_temporary(value)  # type: ignore[attr-defined]
        if left.type != right.type:
            raise self._error("min/max arguments must share a type")
        llvm_type = left.type
        predicate = "<" if take_min else ">"
        if orders_by_call(kind):
            # The call owns both values and returns one of them, the first when they are equal in order.
            first = compare_order(self, left, right, kind, predicate + "=")  # type: ignore[arg-type]
            if self._is_counted(kind):  # type: ignore[attr-defined]
                self._release_managed(self._builder.select(first, right, left), kind)  # type: ignore[attr-defined]
            return self._builder.select(first, left, right, name="minmax")  # type: ignore[attr-defined]
        if isinstance(llvm_type, ir.IntType):
            compare = self._builder.icmp_unsigned if kind == BYTE else self._builder.icmp_signed
            cmp = compare(predicate, left, right, name="cmp")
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
