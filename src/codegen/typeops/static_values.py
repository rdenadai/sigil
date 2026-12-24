"""The values that a type creates: `T.default()`, `T.parse(text)`, `T.lowest()`, and `T.highest()`.

A default is the literal of the type, `0` or `[]` or `Point { x: 0 }`, so that what a literal owns, checks, and
snapshots holds here too.
"""

from __future__ import annotations

from math import inf
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.expressions.text import base_type
from src.analyzer.static_values import INTEGER_ENDS, default_parts, has_declared_default, is_empty_by_default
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
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    MapType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
)
from src.codegen.ffi import compiler_c_function
from src.parser.schema import ASTNode, ASTType

_POINTER = ir.IntType(8).as_pointer()
# The number that `sigil_try_parse` has for each type.
_PARSED: dict[SemanticType, int] = {
    kind: index for index, kind in enumerate((BOOL, BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, CHAR))
}


class StaticValueCodegenMixin:
    """Emit the methods that a type has from the compiler, as values that the caller owns."""

    def _emit_static_value(self: Any, node: ASTNode, kind: SemanticType) -> ir.Value:
        call = node.children[0]
        if call.value == "default":
            value = self._emit_default(kind, node)
        elif call.value == "parse":
            argument = call.metadata.get("bound_arguments", call.children)[0]
            text = self._own_expression_result(argument, self._emit_expression(argument, STRING), STRING)
            value = self._emit_parse(text, kind, node.metadata.get("static_conditions", ()))
        elif kind in INTEGER_ENDS:
            value = ir.Constant(self._llvm_type(kind), INTEGER_ENDS[kind][call.value == "highest"])
        elif kind == CHAR:
            value = ir.Constant(self._llvm_type(kind), 0x10FFFF if call.value == "highest" else 0)
        else:
            value = ir.Constant(self._llvm_type(kind), inf if call.value == "highest" else -inf)
        return self._mark_owned_typeops_result(node, value)

    # Defaults.

    def _emit_default(self: Any, kind: SemanticType, origin: ASTNode) -> ir.Value:
        """Return a new default of a type, which the caller owns."""
        kind = kind.wide or kind
        base = base_type(kind)
        if isinstance(base, ClassType):
            call = self._default_call(kind, origin)
            return self._own_expression_result(call, self._emit_expression(call, kind), kind)
        if isinstance(base, RecordType):
            return self._emit_default_record(kind, origin)
        if isinstance(kind, ArrayType) and kind.length:
            return self._emit_default_array(kind, origin)
        parts = default_parts(kind)
        if parts is None and not is_empty_by_default(kind):
            # Only a derived method of a generic class reaches it, for type arguments with which the analyzer rejects
            # each call.
            self._builder.call(compiler_c_function(self.module, "abort"), ())
            return ir.Constant(self._llvm_type(kind), None)
        literal, value = ASTType.TUPLE_LITERAL, None
        children = [self._default_call(part, origin) for part in parts or ()]
        if isinstance(kind, OptionType):
            literal = ASTType.NONE_LITERAL
        elif isinstance(kind, ArrayType):
            literal = ASTType.ARRAY_LITERAL
        elif isinstance(kind, MapType):
            literal = ASTType.MAP_LITERAL
        elif isinstance(kind, CollectionType):
            literal = ASTType.LIST_LITERAL if kind.name.startswith("list[") else ASTType.SET_LITERAL
        elif kind == STRING:
            literal, value = ASTType.STRING_LITERAL, ""
        elif kind == COMPLEX:
            literal, value = ASTType.COMPLEX_LITERAL, "0i"
        elif parts is None:
            return ir.Constant(self._llvm_type(kind), 0.0 if kind in {FLOAT32, FLOAT64} else 0)
        return self._emit_owned_literal(ASTNode(literal, value, children, origin.token), kind)

    def _emit_owned_literal(self: Any, node: ASTNode, kind: SemanticType) -> ir.Value:
        self._synthetic_node_types[self._keep_synthetic_node(node)] = kind
        return self._own_expression_result(node, self._emit_expression(node, kind), kind)

    def _default_call(self: Any, kind: SemanticType, origin: ASTNode) -> ASTNode:
        """Return a call of `default` on a type, for a part of a literal or for the method of a class."""
        call = ASTNode(ASTType.CALL_EXPRESSION, "default", [], origin.token, {"receiver_type": kind})
        node = ASTNode(ASTType.CLASS_MEMBER_ACCESS, str(kind), [call], origin.token, {"static_type": kind})
        for item in (call, node):
            self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
        return node

    def _emit_default_record(self: Any, kind: SemanticType, origin: ASTNode) -> ir.Value:
        """Write the literal of a record with the fields that have no declared default, and check its invariants."""
        declaration = self._record_declaration_node(base_type(kind).name)
        types = self._record_field_types[self._record_layout_name(kind)]
        fields = [
            ASTNode(ASTType.NAMED_ARGUMENT, name, [self._default_call(types[name], origin)], origin.token)
            for name in (field.value.name for field in declaration.children if not has_declared_default(field))
        ]
        value = self._emit_owned_literal(ASTNode(ASTType.RECORD_LITERAL, kind.name, fields, origin.token), kind)
        check = declaration.metadata.get("contract_check_symbol")
        if check is None:
            return value
        checked = self._emit_value_check(origin, check, value, kind.arguments if isinstance(kind, GenericType) else ())
        self._release_managed(value, kind)
        return checked

    def _emit_default_array(self: Any, kind: ArrayType, origin: ASTNode) -> ir.Value:
        """Fill a fixed array in a loop, which gives each element a value of its own."""
        size, element = ir.IntType(64), self._collection_element_llvm_type(kind.element)
        new = self._static_runtime("sigil_array_new_unset", _POINTER, _POINTER, size)
        put = self._static_runtime("sigil_array_put", ir.VoidType(), _POINTER, size, _POINTER)
        ops = self._void_pointer(self._type_ops_descriptor(kind.element))
        array = self._builder.call(new, (ops, ir.Constant(size, kind.length)), name="default_array")
        slot = self._entry_alloca(element, "default_element")
        start = self._builder.block
        body, done = (self._builder.function.append_basic_block(label) for label in ("default_next", "default_done"))
        self._builder.branch(body)
        self._builder.position_at_end(body)
        index = self._builder.phi(size, name="default_index")
        index.add_incoming(ir.Constant(size, 0), start)
        value = self._emit_default(kind.element, origin)
        self._builder.store(self._builder.zext(value, element) if kind.element == BOOL else value, slot)
        self._builder.call(put, (array, index, self._void_pointer(slot)))
        self._release_managed(value, kind.element)
        following = self._builder.add(index, ir.Constant(size, 1))
        index.add_incoming(following, self._builder.block)
        self._builder.cbranch(self._builder.icmp_unsigned("<", following, ir.Constant(size, kind.length)), body, done)
        self._builder.position_at_end(done)
        return array

    def _emit_default_object(self: Any, node: ASTNode) -> ir.Value:
        """Make the object of a derived `default`: each field takes its declared default, or that of its type."""
        kind = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        layout, _ = self._class_layout_candidates(kind)
        given = dict(zip(node.metadata["default_fields"], node.children, strict=True))
        instance = self._emit_new_object(layout)
        for name in node.metadata["fields"]:
            field = self._class_field_types[layout][name]
            if name not in given:
                self._store_field_default(instance, layout, name, field)
                continue
            value = self._own_expression_result(given[name], self._emit_expression(given[name], field), field)
            self._builder.store(value, self._part(self._builder, instance, self._class_fields[layout][name] + 3))
        return instance

    # Texts.

    def _emit_parse(self: Any, text: ir.Value, kind: SemanticType, conditions: tuple) -> ir.Value:
        """Return the `Result` of reading a text, and release the text."""
        builder, kind = self._builder, kind.wide or kind
        result_type = ResultType(kind, STRING)
        result = ir.Constant(self._llvm_type(result_type), None)
        if kind == STRING:
            result = builder.insert_value(result, ir.Constant(ir.IntType(8), 1), 0)
            result = builder.insert_value(result, text, 1)
        else:
            stored = ir.IntType(8) if kind == BOOL else self._llvm_type(kind)
            slot, error = self._entry_alloca(stored, "parsed"), self._entry_alloca(_POINTER, "parse_error")
            parse = self._static_runtime(
                "sigil_try_parse", ir.IntType(8), _POINTER, ir.IntType(32), _POINTER, _POINTER.as_pointer()
            )
            number = ir.Constant(ir.IntType(32), _PARSED[kind])
            valid = builder.call(parse, (text, number, builder.bitcast(slot, _POINTER), error), name="parse_valid")
            value = builder.load(slot)
            value = builder.trunc(value, ir.IntType(1)) if kind == BOOL else value
            for index, part in enumerate((valid, value, builder.load(error))):
                result = builder.insert_value(result, part, index)
            self._release_managed(text, STRING)
        for check, shown in conditions:
            result = self._emit_parse_condition(result, result_type, check, shown)
        return result

    def _emit_parse_condition(self: Any, result: ir.Value, kind: ResultType, check: Any, shown: str) -> ir.Value:
        """Turn an `Ok` whose value does not meet the condition of a refinement into an `Err`."""
        builder = self._builder
        name = check.codegen_name or check.name
        function = self.module.globals.get(name) or ir.Function(
            self.module, self._callable_function_type(check.type), name=name
        )
        start = builder.block
        parsed, broken, done = (
            builder.function.append_basic_block(label) for label in ("parse_ok", "parse_broken", "parse_done")
        )
        builder.cbranch(builder.trunc(builder.extract_value(result, 0), ir.IntType(1)), parsed, done)
        builder.position_at_end(parsed)
        holds = builder.call(function, (ir.Constant(_POINTER, None), builder.extract_value(result, 1)), name="holds")
        parsed = builder.block
        builder.cbranch(holds, done, broken)
        builder.position_at_end(broken)
        self._release_managed(result, kind)
        failed = ir.Constant(result.type, None)
        failed = builder.insert_value(failed, self._emit_string_value(shown), 2)
        broken = builder.block
        builder.branch(done)
        builder.position_at_end(done)
        merged = builder.phi(result.type, name="parse_result")
        for value, block in ((result, start), (result, parsed), (failed, broken)):
            merged.add_incoming(value, block)
        return merged

    def _static_runtime(self: Any, name: str, returns: ir.Type, *arguments: ir.Type) -> ir.Function:
        return self.module.globals.get(name) or ir.Function(self.module, ir.FunctionType(returns, arguments), name=name)


__all__ = ["StaticValueCodegenMixin"]
