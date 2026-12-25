"""The text of a value: `string(value)`, `value.to_string()`, and `print` of a record, class, Option or Result.

Each type has one function that writes the text of the value at an address. They write to the string that
src/runtime/text.c collects, so nothing in between is allocated. A scalar has no such function: its cast formats it.
"""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.core_methods import ARITHMETIC
from src.analyzer.core_protocols import STRINGABLE
from src.analyzer.expressions.text import base_type, text_parts
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol, source_names
from src.analyzer.iterables import iterated_element
from src.analyzer.types import (
    CHAR,
    INT64,
    NONE,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    EntryType,
    EnumType,
    MapType,
    MatrixType,
    OptionType,
    ProtocolType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
    can_cast,
    is_printable,
)
from src.codegen.record_cells import RecordCellType
from src.parser.schema import ASTNode, ASTType

_POINTER = ir.IntType(8).as_pointer()
_INDEX = ir.IntType(32)


class TextCodegenMixin:
    """Emit the functions that write values as text."""

    def _needs_text(self: Any, operand: ASTNode) -> bool:
        """Report whether the scalar cast cannot format an operand, or cannot see the type it is specialized to."""
        declared = self._analysis["node_types"].get(id(operand))
        kind = self._text_type(operand)
        return kind is not None and (kind != declared or not can_cast(kind, STRING))

    def _text_type(self: Any, operand: ASTNode) -> SemanticType:
        kind = self._node_semantic_type(operand)
        return self._substitute_type(kind, self._type_substitutions) if self._type_substitutions else kind

    def _has_text(self: Any, kind: SemanticType, seen: set[SemanticType] | None = None) -> bool:
        """Report whether a failed assertion can show a value; the analyzer has checked every other use."""
        seen = set() if seen is None else seen
        base = base_type(kind)
        if is_printable(kind) or kind == NONE or kind in seen or isinstance(base, ProtocolType):
            return True
        if isinstance(base, ClassType):
            symbol = self._text_class(kind)
            return not self._has_text_method(kind) or STRINGABLE.name in symbol.protocol_implementations
        parts = text_parts(kind)
        if isinstance(kind, EnumType):
            parts = tuple(part for name in kind.variants() for part in kind.fields(name).values())
        if isinstance(base, RecordType):
            parts = tuple(self._record_field_types[self._record_layout_name(kind)].values())
        if parts is None:
            return False
        seen.add(kind)  # The first part without a text ends the search.
        return all(self._has_text(part, seen) for part in parts)

    def _emit_text_cast(self: Any, node: ASTNode) -> ir.Value:
        """Lower `string(value)` for a value that is not a scalar."""
        operand = node.children[0]
        kind = self._text_type(operand)
        value = self._emit_expression(operand, kind)
        has_complex = self._type_ops_contains_complex(kind)
        if has_complex:
            value = self._own_expression_result(operand, value, kind)
        result = self._emit_text(value, kind)
        if (
            has_complex
            or not self._junction_expression_is_borrowed(operand)
            or self._member_access_returns_call(operand)
        ):
            self._release_expression_temporary(value, kind)
        node.metadata.pop("owned_typeops_result", None)
        return result

    def _emit_text_print(self: Any, argument: ASTNode, kind: SemanticType) -> ir.Value:
        cast = ASTNode(argument.type, argument.value, [argument], argument.token)
        text = self._emit_text_cast(cast)
        result = self._builder.call(self._print_runtime("string", text.type), (text,), name="print_call")
        self._release_managed(text, STRING)
        self._release_call_temporaries([])
        return result

    def _emit_provided_method(self: Any, node: ASTNode, value: ir.Value, kind: SemanticType) -> ir.Value | None:
        """Call a method that the type has from the compiler, or return None for one that it declares."""
        if (declared := node.metadata.get("provided_method")) is not None:
            # `self` in an inherited method has the type of its class here, not of the subclass.
            kind = self._substitute_type(declared, self._type_substitutions)
        if node.value == "to_string" and self._provides_text(kind) and not node.children:
            return self._emit_text(value, kind)
        if node.value in {"equals", "hash", "compare"}:
            return self._emit_provided_equality(node, value, kind, provided=declared is not None)
        if node.value in ARITHMETIC:
            return self._emit_provided_arithmetic(node, value, kind, provided=declared is not None)
        if node.value == "clone":
            return self._emit_provided_clone(value, kind, provided=declared is not None)
        if node.value in {"iter", "reversed"} and iterated_element(kind, node.value) is not None:
            return self._emit_provided_iterator(node.value, value, kind)
        if node.value == "len" and isinstance(kind, TupleType):
            if not kind.variadic:
                return ir.Constant(ir.IntType(64), len(kind.elements))
            return self._builder.call(self._text_runtime("sigil_tuple_len", self._llvm_type(INT64), 1), (value,))
        return None

    def _provides_text(self: Any, kind: SemanticType) -> bool:
        """Report whether the text of a value comes from the compiler, and not from a method of its type."""
        if isinstance(base_type(kind), ProtocolType):
            return "to_string" not in self._protocols[self._protocol_global_name(kind)].methods
        return not isinstance(base_type(kind), ClassType) or not self._has_text_method(kind)

    def _text_class(self: Any, kind: SemanticType) -> ClassSymbol | None:
        """Return the class of a type. Inside the body of `Box[int32]`, the type of `self` is named `Box.int32`."""
        return self._class_symbol_by_name(base_type(kind).name.split(".", 1)[0])

    def _has_text_method(self: Any, kind: SemanticType) -> bool:
        symbol = self._text_class(kind)
        return isinstance(symbol, ClassSymbol) and any(
            "to_string" in owner.methods
            for name in (symbol.name, *symbol.mro[1:])
            if isinstance(owner := symbol.owner(name), ClassSymbol)
        )

    def _emit_text(self: Any, value: ir.Value, kind: SemanticType) -> ir.Value:
        """Return a new string with the text of a value."""
        if kind == STRING:
            self._retain_managed(value, STRING)
            return value
        if can_cast(kind, STRING):
            scalar = ASTNode(ASTType.IDENTIFIER, "text_value")
            self._analysis["node_types"][self._keep_synthetic_node(scalar)] = kind
            return self._cast_to_string(value, ASTNode(ASTType.CAST_EXPRESSION, children=[scalar]))
        printer = self._text_printer(kind)
        slot = self._entry_alloca(value.type, "text_value")
        self._builder.store(value, slot)
        # The runtime holds a collection that it shows.
        held = isinstance(kind, (OptionType, ResultType, TupleType, UnionType)) and self._calls_method(
            kind, "to_string"
        )
        if held:
            self._hold_value(self._builder, kind, slot, release=False)
        text = self._collect_text(self._builder, printer, self._builder.bitcast(slot, _POINTER))
        if held:
            self._hold_value(self._builder, kind, slot, release=True)
        return text

    def _collect_text(self: Any, builder: ir.IRBuilder, printer: ir.Function, address: ir.Value) -> ir.Value:
        builder.call(self._text_runtime("sigil_text_begin", ir.VoidType(), 0), ())
        builder.call(printer, (address,))
        return builder.call(self._text_runtime("sigil_text_end", _POINTER, 0), (), name="text")

    def _emit_text_adapter(self: Any, protocol: ProtocolSymbol, layout: str, kind: SemanticType) -> ir.Constant:
        """Return the `to_string` of a witness, for a record or for a class that declares none."""
        name = f"sigil.protocol.{self._protocol_codegen_name(protocol)}.{layout}.to_string"
        adapter = ir.Function(self.module, ir.FunctionType(_POINTER, (_POINTER,)), name=name)
        adapter.linkage = "internal"
        builder = ir.IRBuilder(adapter.append_basic_block("entry"))
        builder.ret(self._collect_text(builder, self._object_text_writer(layout, kind), adapter.args[0]))
        return adapter.bitcast(_POINTER)

    def _object_text_writer(self: Any, layout: str, kind: SemanticType) -> ir.Function:
        """Return the function that writes the text of what a protocol value points to: an object or a boxed record."""
        name = f".sigil.text.object.{layout}"
        writer = self.module.globals.get(name)
        if isinstance(writer, ir.Function):
            return writer
        writer = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (_POINTER,)), name=name)
        writer.linkage = "private"
        builder = ir.IRBuilder(writer.append_basic_block("entry"))
        if isinstance(base_type(kind), RecordType):
            if self._has_text(kind):
                box = builder.bitcast(writer.args[0], self._record_box_types[layout].as_pointer())
                self._write_part(builder, kind, self._part(builder, box, 2))
            else:
                self._put_text(builder, self._source_type_name(kind))
        else:
            slot = builder.alloca(_POINTER)
            builder.store(writer.args[0], slot)
            self._write_part(builder, ClassType(layout), slot)
        builder.ret_void()
        return writer

    def _text_printer(self: Any, kind: SemanticType) -> ir.Function:
        """Return the function that writes the value at an address."""
        base = base_type(kind)
        if kind in {CHAR, STRING}:
            return self._printing_runtime(f"sigil_print_{kind}_item", 1)
        if isinstance(kind, MatrixType):
            return self._printing_runtime("sigil_matrix_print_item", 1)
        write = (
            self._write_record_text
            if isinstance(base, RecordType)
            else self._write_class_text
            if isinstance(base, ClassType)
            else self._write_protocol_text
            if isinstance(base, ProtocolType)
            else {
                OptionType: self._write_option_text,
                ResultType: self._write_result_text,
                UnionType: self._write_union_text,
                TupleType: self._write_sequence_text if getattr(kind, "variadic", False) else self._write_tuple_text,
                EntryType: self._write_tuple_text,
                MapType: self._write_sequence_text,
                ArrayType: self._write_sequence_text,
                CollectionType: self._write_sequence_text,
                EnumType: self._write_enum_text,
            }.get(type(kind))
        )
        if write is None:
            printer = self._write_none_text() if kind == NONE else self._junction_print_callback(kind)
            if printer is None:
                raise self._error(f"Type '{kind}' has no text")
            return printer
        name = f".sigil.text.{kind}"
        printer = self.module.globals.get(name)
        if isinstance(printer, ir.Function):
            return printer
        printer = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (_POINTER,)), name=name)
        printer.linkage = "private"
        builder = ir.IRBuilder(printer.append_basic_block("entry"))
        write(builder, kind, printer.args[0])
        builder.ret_void()
        return printer

    def _write_part(self: Any, builder: ir.IRBuilder, kind: SemanticType, address: ir.Value) -> None:
        builder.call(self._text_printer(kind), (builder.bitcast(address, _POINTER),))

    def _write_none_text(self: Any) -> ir.Function:
        printer = self.module.globals.get("sigil.text.none")
        if not isinstance(printer, ir.Function):
            printer = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (_POINTER,)), name="sigil.text.none")
            printer.linkage = "private"
            builder = ir.IRBuilder(printer.append_basic_block("entry"))
            self._put_text(builder, "None")
            builder.ret_void()
        return printer

    def _write_record_text(self: Any, builder: ir.IRBuilder, kind: SemanticType, address: ir.Value) -> None:
        layout = self._record_layout_name(kind)
        source = builder.bitcast(address, self._record_types[layout].as_pointer())
        opening = f"{self._source_type_name(kind)} {{ "
        for name, index in self._record_fields[layout].items():
            self._put_text(builder, f"{opening}{name}: ")
            opening = ", "
            field_type = self._record_field_types[layout][name]
            place = self._part(builder, source, index)
            if isinstance(stored := self._stored_field_type(field_type), RecordCellType):
                place = self._cell_content_at(builder, place, stored)
            self._write_part(builder, field_type, place)
        self._put_text(builder, " }" if self._record_fields[layout] else f"{opening}}}")

    def _write_class_text(self: Any, builder: ir.IRBuilder, kind: SemanticType, address: ir.Value) -> None:
        """Write the text of the class that the object has, which can be a subclass of the static one."""
        value = builder.load(builder.bitcast(address, _POINTER.as_pointer()))
        layout, candidates = self._class_layout_candidates(kind)
        if (witness := self._text_witness(layout)) is not None:
            self._write_method_text(builder, value, witness, 0)  # A subclass overrides it.
            return
        own = self._source_type_name(kind)
        others = [
            (name, self._text_witness(name), self._source_type_name(ClassType(name)))
            for name in candidates
            # `Box.string` is a layout of the class, but no object of type `Box[int32]` has it.
            if name.split(".", 1)[0] != layout.split(".", 1)[0]
        ]
        others = [other for other in others if other[1] is not None or other[2] != own]
        if not others:
            self._put_text(builder, own)
            return
        item = builder.bitcast(value, self._class_types[layout].as_pointer())
        vtable = builder.bitcast(builder.load(self._part(builder, item, 1)), _POINTER)
        done = builder.append_basic_block("done")
        for name, witness, text in others:
            found = builder.append_basic_block("class_found")
            following = builder.append_basic_block("class_next")
            builder.cbranch(
                builder.icmp_unsigned("==", vtable, self._vtable_globals[name].bitcast(_POINTER)), found, following
            )
            builder.position_at_end(found)
            if witness is None:
                self._put_text(builder, text)
            else:
                self._write_method_text(builder, value, witness, 0)
            builder.branch(done)
            builder.position_at_end(following)
        self._put_text(builder, own)
        builder.branch(done)
        builder.position_at_end(done)

    def _text_witness(self: Any, layout: str) -> ir.GlobalVariable | None:
        """Return the witness of the `to_string` of a class, or None when the name of the class is its text.

        A `to_string` that performs an effect, blocks, or has another signature does not conform to `Stringable`.
        """
        if not self._has_text_method(ClassType(layout)):
            return None
        return self._protocol_witness_globals.get((STRINGABLE.name, layout, self._protocol_instance_key(STRINGABLE)))

    def _write_protocol_text(self: Any, builder: ir.IRBuilder, kind: SemanticType, address: ir.Value) -> None:
        protocol = self._protocols[self._protocol_global_name(kind)]
        value = builder.load(builder.bitcast(address, self._protocol_llvm_type(kind).as_pointer()))
        data, witness = builder.extract_value(value, 0), builder.extract_value(value, 1)
        if "to_string" in protocol.methods:
            self._write_method_text(builder, data, witness, self._protocol_slots[protocol.type.name]["to_string"])
        elif self._shows_text(protocol):
            write = builder.load(self._part(builder, witness, self._text_slot(protocol)))
            builder.call(builder.bitcast(write, ir.FunctionType(ir.VoidType(), (_POINTER,)).as_pointer()), (data,))
        else:
            self._put_text(builder, self._source_type_name(kind))

    def _shows_text(self: Any, protocol: ProtocolSymbol) -> bool:
        return protocol.type.name in self._analysis.get("shown_protocols", ())

    def _text_slot(self: Any, protocol: ProtocolSymbol) -> int:
        """Return the witness slot of the text writer: it follows the members and the parents."""
        return len(protocol.methods) + 2 * len(protocol.attributes) + len(self._protocol_ancestors(protocol.type))

    def _write_method_text(self: Any, builder: ir.IRBuilder, receiver: ir.Value, witness: ir.Value, slot: int) -> None:
        """Write what `to_string` returns. Whatever the method itself prints goes to the output."""
        method_type = ir.FunctionType(_POINTER, (_POINTER,)).as_pointer()
        method = builder.bitcast(builder.load(self._part(builder, witness, slot)), method_type)
        paused = builder.call(self._text_runtime("sigil_text_pause", _POINTER, 0), ())
        text = builder.call(method, (receiver,))
        builder.call(self._text_runtime("sigil_text_resume", ir.VoidType(), 2), (paused, text))

    def _write_option_text(self: Any, builder: ir.IRBuilder, kind: OptionType, address: ir.Value) -> None:
        source = builder.bitcast(address, self._llvm_type(kind).as_pointer())
        present = builder.load(self._part(builder, source, 0))
        with builder.if_else(present) as (some, none):
            with some:
                self._write_part(builder, kind.inner, self._part(builder, source, 1))
            with none:
                self._put_text(builder, "None")

    def _write_result_text(self: Any, builder: ir.IRBuilder, kind: ResultType, address: ir.Value) -> None:
        source = builder.bitcast(address, self._llvm_type(kind).as_pointer())
        tag = builder.load(self._part(builder, source, 0))
        with builder.if_else(builder.icmp_unsigned("==", tag, ir.Constant(tag.type, 1))) as branches:
            for branch, name, part, index in zip(branches, ("Ok", "Err"), (kind.success, kind.error), (1, 2)):
                with branch:
                    self._put_text(builder, f"{name}(")
                    self._write_part(builder, part, self._part(builder, source, index))
                    self._put_text(builder, ")")

    def _write_union_text(self: Any, builder: ir.IRBuilder, kind: UnionType, address: ir.Value) -> None:
        value = builder.load(builder.bitcast(address, self._llvm_type(kind).as_pointer()))
        tag = builder.extract_value(value, 0)
        done = builder.append_basic_block("done")
        switch = builder.switch(tag, done)
        for index, member in enumerate(kind.members):
            block = builder.append_basic_block(f"member_{index}")
            switch.add_case(ir.Constant(tag.type, index), block)
            builder.position_at_end(block)
            slot = builder.alloca(self._llvm_type(member))
            builder.store(self._union_member_value(builder, value, kind, member), slot)
            self._write_part(builder, member, slot)
            builder.branch(done)
        builder.position_at_end(done)

    def _write_tuple_text(self: Any, builder: ir.IRBuilder, kind: TupleType, address: ir.Value) -> None:
        source = builder.bitcast(address, self._llvm_type(kind).as_pointer())
        opening = "("
        for index, element in enumerate(kind.elements):
            self._put_text(builder, opening)
            opening = ", "
            self._write_part(builder, element, self._part(builder, source, index))
        self._put_text(builder, {0: "()", 1: ",)"}.get(len(kind.elements), ")"))

    def _write_sequence_text(self: Any, builder: ir.IRBuilder, kind: SemanticType, address: ir.Value) -> None:
        name = (
            "map"
            if isinstance(kind, MapType)
            else "tuple"
            if isinstance(kind, TupleType)
            else str(kind).partition("[")[0]
        )
        parts = (text_parts(kind) or ())[: 2 if name == "map" else 1]
        printers = [self._text_printer(part) for part in parts]
        runtime = self._printing_runtime(f"sigil_print_{name}", 1 + len(parts))
        source = builder.load(builder.bitcast(address, _POINTER.as_pointer()))
        builder.call(runtime, (source, *(builder.bitcast(printer, _POINTER) for printer in printers)))

    @staticmethod
    def _part(builder: ir.IRBuilder, source: ir.Value, index: int) -> ir.Value:
        return builder.gep(source, [ir.Constant(_INDEX, 0), ir.Constant(_INDEX, index)])

    @staticmethod
    def _source_type_name(kind: SemanticType) -> str:
        """Return the name that the source gives a type, without its module, enum, and type arguments."""
        return source_names(base_type(kind).name.split(".", 1)[0]).rpartition("::")[2]

    def _put_text(self: Any, builder: ir.IRBuilder, text: str) -> None:
        data = bytearray(text.encode() + b"\0")
        name = f".sigil.text.part.{text}"
        constant = self.module.globals.get(name)
        if not isinstance(constant, ir.GlobalVariable):
            constant = ir.GlobalVariable(self.module, ir.ArrayType(ir.IntType(8), len(data)), name=name)
            constant.linkage = "private"
            constant.global_constant = True
            constant.initializer = ir.Constant(constant.value_type, data)
        builder.call(self._text_runtime("sigil_put", ir.VoidType(), 1), (builder.bitcast(constant, _POINTER),))

    def _text_runtime(self: Any, name: str, returns: ir.Type, pointers: int) -> ir.Function:
        return self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(returns, (_POINTER,) * pointers), name=name
        )
