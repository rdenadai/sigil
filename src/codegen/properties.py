"""Lowering of tests with parameters: one function that runs a case, and the shapes of its arguments (SEP-054)."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import source_names
from src.analyzer.testing import GENERATED_SCALARS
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
    NONE,
    STRING,
    ArrayType,
    CollectionType,
    GenericType,
    MapType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
)
from src.codegen.union_typeops import union_inline_index
from src.parser.properties import generator_name
from src.parser.schema import ASTNode

POINTER = ir.IntType(8).as_pointer()
INT = ir.IntType(64)
# The numbers of shape_kind in src/runtime/testing/property.h.
OPAQUE = 0
SCALARS: dict[SemanticType, int] = {
    kind: number
    for number, kind in enumerate((NONE, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING), start=1)
}
LIST, SET, MAP, ARRAY, VARIADIC_TUPLE, TUPLE, OPTION, RESULT, UNION, RECORD = range(11, 21)


class PropertiesCodegenMixin:
    def _property_runtime(self: Any, name: str, returns: ir.Type, parameters: tuple[ir.Type, ...]) -> ir.Function:
        return self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(returns, parameters), name=name
        )

    def _emit_property_case(self: Any, test: ASTNode) -> ir.Function:
        """Emit the function that makes the arguments of one case and calls the test with them."""
        symbol = self._analysis["symbols"][test.value.name]
        void = ir.VoidType()
        case = ir.Function(self.module, ir.FunctionType(void, ()), name=f"{symbol.codegen_name}.case")
        case.linkage = "internal"
        previous, self._builder = self._builder, ir.IRBuilder(case.append_basic_block("entry"))
        generate = self._property_runtime("sigil_property_generate", void, (POINTER, POINTER))
        show = self._property_runtime("sigil_property_argument", void, (POINTER, POINTER, POINTER))
        arguments = []
        for param, kind in zip(test.value.params, symbol.type.parameters, strict=True):
            # C writes the value, with the padding that a container gives it.
            size = self._type_ops_size(kind) if self._type_ops_supported(kind) else 0
            room = self._builder.alloca(ir.ArrayType(INT, size // 8 + 2), name=param.name)
            self._builder.store(ir.Constant(room.type.pointee, None), room)
            slot = self._builder.bitcast(room, self._llvm_type(kind).as_pointer())
            place = self._builder.bitcast(room, POINTER)
            shape = self._shape(kind)
            explicit = self._analysis["symbols"].get(generator_name(test.value.name, param.name))
            if explicit is None:
                self._builder.call(generate, (shape, place))
            else:
                generator = self.module.globals[explicit.codegen_name]
                self._builder.store(self._builder.call(generator, (ir.Constant(POINTER, None),)), slot)
            self._builder.call(show, (self._emit_string(param.name), shape, place))
            arguments.append(self._builder.load(slot))
        self._builder.call(self.module.globals[symbol.codegen_name], (ir.Constant(POINTER, None), *arguments))
        for argument, kind in zip(arguments, symbol.type.parameters, strict=True):
            if kind not in GENERATED_SCALARS or kind == STRING:
                self._release_managed(argument, kind)
        self._builder.ret_void()
        self._builder = previous
        return case

    def _shape(self: Any, kind: SemanticType) -> ir.Constant:
        """Return a pointer to the constant that describes how values of `kind` lie in memory."""
        name = f".sigil.shape.{kind}"
        existing = self.module.globals.get(name)
        if existing is not None:
            return existing.bitcast(POINTER)
        layout = ir.LiteralStructType(
            (INT, POINTER, POINTER, INT, INT, POINTER.as_pointer(), INT.as_pointer(), POINTER.as_pointer())
        )
        shape = ir.GlobalVariable(self.module, layout, name=name)
        shape.linkage = "internal"
        shape.global_constant = True
        number, parts, offsets, fields = self._shape_parts(kind)
        # A record can hold itself through a list, so its shape exists before its parts do.
        # A record is shown as its literal, which has no type arguments.
        shown = source_names(str(kind)).partition("[")[0] if number == RECORD else source_names(str(kind))
        supported = self._type_ops_supported(kind)
        ops = self._type_ops_descriptor(kind).bitcast(POINTER) if supported else ir.Constant(POINTER, None)
        shape.initializer = ir.Constant(
            layout,
            [
                ir.Constant(INT, number),
                ops,
                self._constant_text(shown),
                ir.Constant(INT, kind.length if isinstance(kind, ArrayType) else 0),
                ir.Constant(INT, len(parts)),
                self._constant_array(f"{name}.parts", POINTER, [self._shape(part) for part in parts]),
                self._constant_array(f"{name}.offsets", INT, offsets),
                self._constant_array(f"{name}.fields", POINTER, [self._constant_text(field) for field in fields]),
            ],
        )
        return shape.bitcast(POINTER)

    def _shape_parts(
        self: Any, kind: SemanticType
    ) -> tuple[int, tuple[SemanticType, ...], list[ir.Constant], tuple[str, ...]]:
        """The number of the shape, its parts, where each starts for the inline kinds, and the names of its fields."""
        if kind in SCALARS:
            return SCALARS[kind], (), [], ()
        if not self._type_ops_supported(kind):
            return OPAQUE, (), [], ()
        if isinstance(kind, CollectionType) and kind.name.startswith(("list[", "set[")):
            return LIST if kind.name.startswith("list[") else SET, (kind.element,), [], ()
        if isinstance(kind, ArrayType):
            return ARRAY, (kind.element,), [], ()
        if isinstance(kind, MapType):
            return MAP, (kind.key, kind.value), [], ()
        if isinstance(kind, TupleType):
            if kind.variadic:
                return VARIADIC_TUPLE, kind.elements[:1], [], ()
            return TUPLE, kind.elements, self._field_offsets(kind, range(len(kind.elements))), ()
        if isinstance(kind, OptionType):
            return OPTION, (kind.inner,), self._field_offsets(kind, [1]), ()
        if isinstance(kind, ResultType):
            return RESULT, (kind.success, kind.error), self._field_offsets(kind, [1, 2]), ()
        if isinstance(kind, UnionType) and COMPLEX not in kind.members:
            fields = [union_inline_index(kind, member) or 1 for member in kind.members]
            return UNION, kind.members, self._field_offsets(kind, fields), ()
        base = kind.base if isinstance(kind, GenericType) else kind
        if isinstance(base, RecordType):
            members = self._record_field_types[self._record_layout_name(kind)]
            return RECORD, tuple(members.values()), self._field_offsets(kind, range(len(members))), tuple(members)
        return OPAQUE, (), [], ()

    def _field_offsets(self: Any, kind: SemanticType, fields: Any) -> list[ir.Constant]:
        start = ir.Constant(self._llvm_type(kind).as_pointer(), None)
        zero = ir.Constant(ir.IntType(32), 0)
        return [start.gep((zero, ir.Constant(ir.IntType(32), field))).ptrtoint(INT) for field in fields]

    def _constant_array(self: Any, name: str, element: ir.Type, items: list[ir.Constant]) -> ir.Constant:
        if not items:
            return ir.Constant(element.as_pointer(), None)
        array = ir.GlobalVariable(self.module, ir.ArrayType(element, len(items)), name=name)
        array.linkage = "internal"
        array.global_constant = True
        array.initializer = ir.Constant(array.value_type, items)
        return array.bitcast(element.as_pointer())

    def _constant_text(self: Any, text: str) -> ir.Constant:
        data = bytearray(text.encode() + b"\0")
        name = self.module.scope.deduplicate(".sigil.shape.text")
        return self._constant_array(name, ir.IntType(8), [ir.Constant(ir.IntType(8), byte) for byte in data])


__all__ = ["PropertiesCodegenMixin"]
