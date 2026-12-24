"""Printing of collection values in LLVM IR."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import CHAR, STRING, ArrayType, CollectionType, MapType, MatrixType, SemanticType, TupleType
from src.parser.schema import ASTNode
from src.codegen.ffi import compiler_c_function


class CollectionPrintingCodegenMixin:
    """Print a collection by giving the runtime a function that prints each element."""

    def _emit_collection_print(self: Any, argument: ASTNode, semantic_type: SemanticType) -> ir.Value:
        printer = self._value_printer(semantic_type)
        if printer is None:
            raise self._error(f"print does not support argument type '{semantic_type}'")
        value = self._emit_expression(argument, semantic_type)
        slot = self._entry_alloca(value.type, "print_value")
        self._builder.store(value, slot)
        self._builder.call(printer, (self._builder.bitcast(slot, ir.IntType(8).as_pointer()),))
        result = self._emit_print_character(self._builder, "\n")
        if not self._junction_expression_is_borrowed(argument):
            self._release_expression_temporary(value, semantic_type)
        self._release_call_temporaries([])
        return result

    def _value_printer(self: Any, semantic_type: SemanticType) -> ir.Function | None:
        """Return the function that prints the value at an address, or None for a type without a printed form."""
        if semantic_type in {CHAR, STRING}:
            return self._printing_runtime(f"sigil_print_{semantic_type}_item", 1)
        if isinstance(semantic_type, MatrixType):
            return self._printing_runtime("sigil_matrix_print_item", 1)
        if isinstance(semantic_type, TupleType) and not semantic_type.variadic:
            elements = semantic_type.elements
        elif isinstance(semantic_type, MapType):
            elements = (semantic_type.key, semantic_type.value)
        elif isinstance(semantic_type, TupleType):
            elements = semantic_type.elements[:1]
        elif isinstance(semantic_type, (CollectionType, ArrayType)):
            elements = (semantic_type.element,)
        else:
            return self._junction_print_callback(semantic_type)
        name = f".sigil.print.{semantic_type}"
        printer = self.module.globals.get(name)
        if isinstance(printer, ir.Function):
            return printer
        element_printers = [self._value_printer(element) for element in elements]
        if any(element_printer is None for element_printer in element_printers):
            return None
        pointer = ir.IntType(8).as_pointer()
        printer = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name=name)
        printer.linkage = "private"
        builder = ir.IRBuilder(printer.append_basic_block("entry"))
        if isinstance(semantic_type, TupleType) and not semantic_type.variadic:
            zero = ir.Constant(ir.IntType(32), 0)
            source = builder.bitcast(printer.args[0], self._llvm_type(semantic_type).as_pointer())
            self._emit_print_character(builder, "(")
            for index, element_printer in enumerate(element_printers):
                if index:
                    self._emit_print_character(builder, ",")
                    self._emit_print_character(builder, " ")
                item = builder.gep(source, [zero, ir.Constant(ir.IntType(32), index)])
                builder.call(element_printer, (builder.bitcast(item, pointer),))
            if len(element_printers) == 1:
                self._emit_print_character(builder, ",")
            self._emit_print_character(builder, ")")
        else:
            kind = "tuple" if isinstance(semantic_type, TupleType) else semantic_type.name.partition("[")[0]
            runtime = self._printing_runtime(f"sigil_print_{kind}", 1 + len(element_printers))
            source = builder.load(builder.bitcast(printer.args[0], pointer.as_pointer()))
            builder.call(runtime, (source, *(builder.bitcast(item, pointer) for item in element_printers)))
        builder.ret_void()
        return printer

    def _printing_runtime(self: Any, name: str, pointer_count: int) -> ir.Function:
        pointer = ir.IntType(8).as_pointer()
        return self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,) * pointer_count), name=name
        )

    def _emit_print_character(self: Any, builder: ir.IRBuilder, character: str) -> ir.Value:
        integer = ir.IntType(32)
        putchar = compiler_c_function(self.module, "putchar")
        return builder.call(putchar, (ir.Constant(integer, ord(character)),))
