"""The end of a program that ran an invalid operation: a message with the position, then a trap."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.parser.schema import ASTNode

_POINTER = ir.IntType(8).as_pointer()
_PLACE = ir.IntType(64)
# The keys also name the blocks, from which an evaluation at compile time reads the reason (src/comptime/instrument.py).
_MESSAGES = {
    "abs_minimum": "abs: integer overflow",
    "class_decorator_identity": "a class decorator returned another object",
    "complex_div_zero": "complex division by zero",
    "compound_division_overflow": "integer overflow",
    "compound_option_none": "compound assignment to None",
    "compound_overflow": "integer overflow",
    "division_by_zero": "division by zero",
    "integer_overflow": "integer overflow",
    "invalid_byte_cast": "the value does not fit byte",
    "invalid_float_cast": "the float value does not fit the integer type",
    "invalid_int_cast": "the parsed value does not fit the integer type",
    "invalid_shift": "the shift count is negative, or not less than the number of bits",
    "invalid_string_char": "char: the string does not hold exactly one character",
    "negative_exponent": "integer power with a negative exponent",
    "out_of_memory": "out of memory",
    "protocol_field_write": "a record field cannot be assigned through a protocol",
    "quotient_overflow": "integer overflow",
    "self_mismatch": "the two values of a protocol method have different types",
    "zero_step": "the step of a range is zero",
}


class TrapsCodegenMixin:
    _builder: ir.IRBuilder
    module: ir.Module

    def _trap_if(self: Any, condition: ir.Value, reason: str) -> None:
        """Stop the program with the message of `reason` when `condition` holds."""
        continue_block = self._builder.function.append_basic_block(f"after_{reason}_guard")
        self._builder.cbranch(condition, self._trap_target(reason), continue_block)
        self._builder.position_at_end(continue_block)

    def _trap_target(self: Any, reason: str, builder: ir.IRBuilder | None = None) -> ir.Block:
        """Return the block that reports `reason` and traps, for a branch from the current block.

        The checks of a function share one block for each reason, and a phi has their positions. An adapter, which has a
        `builder` of its own, belongs to no position.
        """
        source = builder or self._builder
        filename, line, column = self._source_place if builder is None else ("", 0, 0)
        key = (source.function.name, reason, filename)
        if key not in self._trap_places:
            block = source.function.append_basic_block(f"trap_{reason}")
            trap_builder = ir.IRBuilder(block)
            place = trap_builder.phi(_PLACE, name="place")
            report = self.module.globals.get("sigil_trap_report") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (_POINTER, _POINTER, _PLACE)), name="sigil_trap_report"
            )
            texts = (self._static_string(_MESSAGES[reason]), self._static_string(filename))
            trap_builder.call(report, (*texts, place))
            self._emit_trap(trap_builder)
            self._trap_places[key] = place
        place = self._trap_places[key]
        place.add_incoming(ir.Constant(_PLACE, line << 32 | column), source.block)
        return place.parent

    def _emit_trap(self: Any, builder: ir.IRBuilder | None = None) -> None:
        """End the current block with a trap that has no message: the program cannot reach it."""
        builder = builder or self._builder
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        builder.call(trap, ())
        builder.unreachable()

    def _emit_out_of_memory(self: Any, builder: ir.IRBuilder) -> None:
        """End the current block, which found that an allocation failed."""
        stop = self.module.globals.get("sigil_out_of_memory") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="sigil_out_of_memory"
        )
        builder.call(stop, ())
        builder.unreachable()

    def _source_place_arguments(self: Any) -> tuple[ir.Value, ir.Value]:
        """Return the current position for a function of the runtime that can stop the program."""
        filename, line, column = self._source_place
        return self._static_string(filename), ir.Constant(_PLACE, line << 32 | column)

    def _enter_source_place(self: Any, node: ASTNode) -> tuple[str, int, int]:
        """Make `node` the position of the checks that follow, and return the one before."""
        before = self._source_place
        if node.token is not None and node.token.line > 0:
            self._source_place = (node.token.filename, node.token.line, node.token.column)
        return before
