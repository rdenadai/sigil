"""String template lowering."""

from __future__ import annotations

from llvmlite import ir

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
    ClassType,
    GenericType,
)
from src.parser.schema import ASTNode, ASTType


class StringTemplateCodegenMixin:
    def _emit_string_template(self, node: ASTNode) -> ir.Value:
        pieces = []
        owned = []
        for child in node.children:
            child_type = self._analysis["node_types"].get(id(child))
            if child.type == ASTType.STRING_LITERAL:
                piece = self._emit_string_value(str(child.value))
            elif child_type == STRING:
                piece = self._emit_expression(child, STRING)
            elif child_type == COMPLEX:
                value = self._emit_expression(child, COMPLEX)  # type: ignore[attr-defined]
                piece = self._format_complex_value(value)
                if child.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, COMPLEX)  # type: ignore[attr-defined]
            elif child_type in {BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64}:
                value = self._emit_expression(child, child_type)
                piece = self._format_string_value(value, child, child_type)
            elif isinstance(child_type, ClassType) or (
                isinstance(child_type, GenericType) and isinstance(child_type.base, ClassType)
            ):
                piece = self._emit_stringable(child, child_type)
            else:
                raise self._error(f"string interpolation does not support value type {child_type}")
            if child_type != STRING or not self._operand_is_borrowed(child):  # type: ignore[attr-defined]
                owned.append(piece)
                # A later piece can leave the template, by an error or by the cancellation of an await.
                if not child.metadata.get("owned_typeops_result") or child_type != STRING:
                    self._track_expression_temporary(piece, STRING)  # type: ignore[attr-defined]
            pieces.append(piece)

        pointer = ir.IntType(8).as_pointer()
        storage = self._entry_alloca(ir.ArrayType(pointer, len(pieces)), "template_pieces")  # type: ignore[attr-defined]
        for index, piece in enumerate(pieces):
            slot = self._builder.gep(
                storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
            self._builder.store(piece, slot)
        runtime = self.module.globals.get("sigil_string_concat") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer.as_pointer(), ir.IntType(64))),
            name="sigil_string_concat",
        )
        result = self._builder.call(
            runtime,
            (
                self._builder.gep(storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)]),
                ir.Constant(ir.IntType(64), len(pieces)),
            ),
            name="string_template",
        )
        for piece in owned:
            self._release_expression_temporary(piece, STRING)  # type: ignore[attr-defined]
        return result

    def _format_string_value(self, value: ir.Value, node: ASTNode, semantic_type: object) -> ir.Value:
        cast_node = ASTNode(type=ASTType.CAST_EXPRESSION, children=[node], token=node.token)
        return self._cast_to_string(value, cast_node)

    def _format_complex_value(self, value: ir.Value) -> ir.Value:
        """Format a complex value with the same text as print."""
        double = ir.DoubleType()
        module = self.module  # type: ignore[attr-defined]
        runtime = module.globals.get("sigil_format_complex") or ir.Function(
            module, ir.FunctionType(ir.IntType(8).as_pointer(), (double, double)), name="sigil_format_complex"
        )
        builder = self._builder  # type: ignore[attr-defined]
        loaded = builder.load(value, name="format_complex")
        real = builder.extract_value(loaded, 0, name="format_complex_real")
        imag = builder.extract_value(loaded, 1, name="format_complex_imag")
        return builder.call(runtime, (real, imag), name="complex_as_string")

    def _emit_stringable(self, node: ASTNode, semantic_type: ClassType | GenericType) -> ir.Value:
        if node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            raise self._error("string interpolation requires a Stringable class value")
        call = ASTNode(type=ASTType.CALL_EXPRESSION, value="to_string", children=[], token=node.token)
        member = ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value=node.value, children=[call], token=node.token)
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            receiver = self._emit_expression(node)
            if self._junction_expression_is_borrowed(node) and not self._member_access_returns_call(node):  # type: ignore[attr-defined]
                return self._emit_member_access(member, receiver, semantic_type)  # type: ignore[attr-defined]
            self._track_expression_temporary(receiver, semantic_type)  # type: ignore[attr-defined]
            result = self._emit_member_access(member, receiver, semantic_type)
            self._release_expression_temporary(receiver, semantic_type)  # type: ignore[attr-defined]
            return result
        return self._emit_member_access(member)
