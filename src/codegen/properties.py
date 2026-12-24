"""Lowering of tests with parameters: one function that runs a case, and the shapes of its arguments (SEP-054)."""

from __future__ import annotations

from math import inf
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import source_names
from src.analyzer.testing import GENERATED_SCALARS
from src.analyzer.type_parts import component_types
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
from src.codegen.record_cells import RecordCellType
from src.codegen.contracts import place_of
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
# The ends of the integer types, for the domains of refinement types.
INTEGERS = {BYTE: (0, 255), INT8: (-(2**7), 2**7 - 1), INT32: (-(2**31), 2**31 - 1), INT64: (-(2**63), 2**63 - 1)}
LIST, SET, MAP, ARRAY, VARIADIC_TUPLE, TUPLE, OPTION, RESULT, UNION, RECORD, CELL = range(11, 22)


def _shape_name(kind: SemanticType) -> str:
    """Name the shape of a type. The code generator knows a refinement type by the name of its base."""
    name = f".sigil.shape.{kind}"
    parts: list[Any] = list(component_types(kind))
    if all(part.wide is None for part in parts):
        return name
    return f"{name}.{'.'.join('' if part.wide is None else part.symbol.codegen_name for part in parts)}"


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
        name = _shape_name(kind)
        existing = self.module.globals.get(name)
        if existing is not None:
            return existing.bitcast(POINTER)
        layout = ir.LiteralStructType(
            (INT, POINTER, POINTER, INT, INT, POINTER.as_pointer(), INT.as_pointer(), POINTER.as_pointer(), POINTER)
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
                ir.Constant(POINTER, None) if kind.wide is None else self._refinement(kind, name),
            ],
        )
        return shape.bitcast(POINTER)

    def _refinement(self: Any, kind: Any, name: str) -> ir.Constant:
        """Return a pointer to the condition of a refinement type, and to what the analyzer could read in it."""
        domain = kind.symbol.domain
        first, last = INTEGERS.get(kind.wide, (0, 0))
        low, high = 0, 0
        if kind.wide in INTEGERS:
            # The factors `n` of the numbers `step * n + remainder` between the two ends.
            least = first if domain.low is None else max(first, domain.low)
            most = last if domain.high is None else min(last, domain.high)
            low, high = -((domain.remainder - least) // domain.step), (most - domain.remainder) // domain.step
            if low > high:
                low, high = 1, 0
        is_float = kind.wide in {FLOAT32, FLOAT64}
        ends = (domain.low, domain.high) if is_float else (None, None)
        float_ends = [end if limit is None else limit for limit, end in zip(ends, (-inf, inf), strict=True)]
        conditions = [clause.metadata["text"] for clause in kind.symbol.clauses]
        values = [
            self._refinement_test(kind, name).bitcast(POINTER),
            self._constant_text(kind.symbol.name),
            self._constant_text(", and ".join(conditions)),
            *(ir.Constant(INT, number) for number in (low, high, domain.step, domain.remainder)),
            *(ir.Constant(ir.DoubleType(), end) for end in float_ends),
            ir.Constant(INT, domain.shortest),
            ir.Constant(INT, 2**64 - 1 if domain.longest is None else max(domain.longest, 0)),
        ]
        layout = ir.LiteralStructType([value.type for value in values])
        constant = ir.GlobalVariable(self.module, layout, name=f"{name}.refinement")
        constant.linkage = "internal"
        constant.global_constant = True
        constant.initializer = ir.Constant(layout, values)
        return constant.bitcast(POINTER)

    def _refinement_test(self: Any, kind: Any, name: str) -> ir.Function:
        """Emit the function that tells whether a value satisfies each condition of its type."""
        test = ir.Function(self.module, ir.FunctionType(ir.IntType(8), (POINTER,)), name=f"{name}.holds")
        test.linkage = "internal"
        builder = ir.IRBuilder(test.append_basic_block("entry"))
        value = builder.load(builder.bitcast(test.args[0], self._llvm_type(kind.wide).as_pointer()))
        refused = test.append_basic_block("refused")
        for clause, check in zip(kind.symbol.clauses, kind.symbol.checks, strict=True):
            function = self.module.globals.get(check.codegen_name) or ir.Function(
                self.module, self._callable_function_type(check.type), name=check.codegen_name
            )
            if clause.metadata["can_stop"]:
                enter = self._contract_runtime("sigil_contract_enter", POINTER, POINTER)
                text = f"{clause.metadata['source_text']}\n  --> {place_of(clause)}"
                outer = builder.call(enter, (self._constant_text(text),))
            answer = builder.call(function, (ir.Constant(POINTER, None), value))
            if clause.metadata["can_stop"]:
                builder.call(self._contract_runtime("sigil_contract_leave", ir.VoidType(), POINTER), (outer,))
            holds = test.append_basic_block("holds")
            builder.cbranch(answer, holds, refused)
            builder.position_at_end(holds)
        builder.ret(ir.Constant(ir.IntType(8), 1))
        ir.IRBuilder(refused).ret(ir.Constant(ir.IntType(8), 0))
        return test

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
            names, indexes, stored = zip(*self._stored_fields(self._record_layout_name(kind)), strict=True)
            return RECORD, stored, self._field_offsets(kind, indexes), names
        if isinstance(kind, RecordCellType):
            return CELL, (kind.content,), [], ()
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
