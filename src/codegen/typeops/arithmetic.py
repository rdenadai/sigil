"""`x.add(y)` and the other arithmetic methods of the types that have them from the compiler."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.core_methods import core_method_root
from src.analyzer.expressions.arithmetic import OPERATORS
from src.analyzer.expressions.text import base_type
from src.analyzer.types import (
    BYTE,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    ClassType,
    GenericType,
    MatrixType,
    ProtocolType,
    RecordType,
    SemanticType,
)
from src.codegen.ffi import compiler_c_function
from src.parser.schema import ASTNode

_POINTER = ir.IntType(8).as_pointer()
_NUMBERS = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}


class ArithmeticTypeOpsCodegenMixin:
    """Emit the operations of numbers, matrices and the records that derive them."""

    def _emit_provided_arithmetic(
        self: Any, node: ASTNode, value: ir.Value, kind: SemanticType, *, provided: bool
    ) -> ir.Value | None:
        """Lower a method that the type has from the compiler, or return None for one that it declares."""
        kind = kind.wide or kind
        base = base_type(kind)
        if not provided:
            # A generic body calls the method of its bound, which this type may declare itself.
            if "resolved_method_owner" not in node.metadata or isinstance(base, ProtocolType):
                return None
            if isinstance(base, ClassType) and (
                "core_operation" not in node.metadata
                or core_method_root(self._layout_symbol(base.name), node.value) is not None
            ):
                return None
        if not self._is_counted(kind):
            with self._provided_arguments(node) as arguments:
                operands = [value, *(self._emit_expression(argument, kind) for argument in arguments)]
            return self._emit_arithmetic(node, operands, kind)
        # The receiver belongs to its variable, which the argument can replace.
        operands = [self._acquire_value(value, kind, track=True)]
        with self._provided_arguments(node) as arguments:
            for argument in arguments:
                operand = self._own_expression_result(argument, self._emit_expression(argument, kind), kind)
                self._track_expression_temporary(operand, kind)
                operands.append(operand)
        result = self._emit_arithmetic(node, operands, kind)
        for operand in operands:
            self._release_expression_temporary(operand, kind)
        return result

    def _emit_arithmetic(self: Any, node: ASTNode, operands: list[ir.Value], kind: SemanticType) -> ir.Value:
        """Return a new value that the caller owns. The caller holds the operands."""
        kind = kind.wide or kind
        if isinstance(base_type(kind), RecordType):
            return self._emit_record_arithmetic(node, operands, kind)
        if kind not in _NUMBERS and not isinstance(kind, MatrixType):
            # Only a derived method of a generic class reaches it, for type arguments with which the analyzer rejects
            # each call.
            self._builder.call(compiler_c_function(self.module, "abort"), ())
            return ir.Constant(self._llvm_type(kind), None)
        if node.value == "negate":
            result = self._emit_negation(operands[0], kind)
        else:
            operator = next(symbol for symbol, method in OPERATORS.items() if method == node.value)
            result = self._emit_scalar_compound_value(f"{operator}=", *operands, kind, kind)
        return self._acquire_value(result, kind) if kind == COMPLEX else result

    def _emit_negation(self: Any, operand: ir.Value, kind: SemanticType, *, proven: Collection[str] = ()) -> ir.Value:
        if kind == COMPLEX:
            part = ir.Constant(ir.DoubleType(), 0.0)
            zero = self._entry_alloca(self._complex_type, "complex_zero")
            self._builder.store(ir.Constant(self._complex_type, [part, part]), zero)
            return self._emit_complex_binary("-", zero, operand)
        if isinstance(operand.type, ir.IntType):
            return self._checked_integer_operation("-", ir.Constant(operand.type, 0), operand, proven=proven)
        return self._builder.fneg(operand, name="negated")

    def _emit_record_arithmetic(self: Any, node: ASTNode, operands: list[ir.Value], kind: SemanticType) -> ir.Value:
        """Apply the operation to each field, and check what a literal of the record checks."""
        layout = self._record_layout_name(kind)
        result = ir.Constant(self._record_types[layout], None)
        for name, field in self._record_field_types[layout].items():
            value = self._emit_arithmetic(node, [self._record_field(item, layout, name) for item in operands], field)
            if field.wide is not None:
                value = self._emit_value_check(node, field.symbol.check, value)
            if isinstance(field, MatrixType):
                frozen = self._copy_frozen_record_field(value, field)
                self._release_managed(value, field)
                value = frozen
            result = self._with_record_field(result, layout, name, value)
        check = self._record_declaration_node(base_type(kind).name).metadata.get("contract_check_symbol")
        if check is None:
            return result
        checked = self._emit_value_check(node, check, result, kind.arguments if isinstance(kind, GenericType) else ())
        self._release_managed(result, kind)
        return checked

    def _emit_value_check(
        self: Any, node: ASTNode, check: Any, value: ir.Value, arguments: tuple[SemanticType, ...] = ()
    ) -> ir.Value:
        """Call the function that stops the program when a value breaks its condition, and returns it otherwise."""
        name, signature = check.codegen_name or check.name, check.type
        if arguments:
            name = self._specialized_function_name(name, arguments)
            signature = self._substitute_type(signature, dict(zip(check.type_parameters, arguments, strict=True)))
        function = self.module.globals.get(name)
        if not isinstance(function, ir.Function):
            function = ir.Function(self.module, self._callable_function_type(signature), name=name)
            if arguments:
                # The literals of the record make the function. A program without one has no value to check.
                function.linkage = "extern_weak"
        self._emit_contract_call(node)
        return self._builder.call(function, (ir.Constant(_POINTER, None), value), name="checked")
