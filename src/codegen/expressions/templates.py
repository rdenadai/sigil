"""String template lowering."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import BOOL, BYTE, CHAR, COMPLEX, FLOAT32, FLOAT64, INT8, INT32, INT64, STRING, ClassType
from src.parser.schema import ASTNode, ASTType


class StringTemplateCodegenMixin:
    def _emit_string_template(self, node: ASTNode) -> ir.Value:
        pieces = []
        for child in node.children:
            child_type = self._analysis["node_types"].get(id(child))
            if child.type == ASTType.STRING_LITERAL:
                piece = self._emit_string_value(str(child.value))
            elif child_type == STRING:
                piece = self._emit_expression(child, STRING)
            elif child_type in {BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}:
                value = self._emit_expression(child, child_type)
                piece = self._format_string_value(value, child, child_type)
            elif isinstance(child_type, ClassType):
                piece = self._emit_stringable(child, child_type)
            else:
                raise self._error(f"string interpolation does not support value type {child_type}")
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
        for child, piece in zip(node.children, pieces, strict=True):
            if self._analysis["node_types"].get(id(child)) != STRING or child.type not in {  # type: ignore[attr-defined]
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
            }:
                if child.metadata.get("owned_typeops_result") and self._analysis["node_types"].get(id(child)) == STRING:  # type: ignore[attr-defined]
                    self._release_expression_temporary(piece, STRING)  # type: ignore[attr-defined]
                else:
                    self._release_managed(piece, STRING)
        return result

    def _format_string_value(self, value: ir.Value, node: ASTNode, semantic_type: object) -> ir.Value:
        cast_node = ASTNode(type=ASTType.CAST_EXPRESSION, children=[node], token=node.token)
        return self._cast_to_string(value, cast_node)

    def _emit_stringable(self, node: ASTNode, semantic_type: ClassType) -> ir.Value:
        if node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            raise self._error("string interpolation requires a Stringable class value")
        call = ASTNode(type=ASTType.CALL_EXPRESSION, value="to_string", children=[], token=node.token)
        member = ASTNode(type=ASTType.CLASS_MEMBER_ACCESS, value=node.value, children=[call], token=node.token)
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            return self._emit_member_access(member, self._emit_expression(node), semantic_type)
        return self._emit_member_access(member)
