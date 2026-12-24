"""Give each branch of `if values > 0` a view with the members that go there."""

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import JunctionType
from src.parser.schema import ASTType


class JunctionNarrowingCodegenMixin:
    def _narrows_junction(self: Any, conditional) -> bool:
        """Report `if values > 0` with at most an `else`, where `values` is a name for a junction."""
        arms = conditional.children
        return (
            (len(arms) == 1 or len(arms) == 2 and arms[1].type == ASTType.ELSE_STATEMENT)
            and arms[0].type != ASTType.ELSE_STATEMENT
            and self._junction_narrowing_source(arms[0].value) is not None
        )

    def _junction_narrowing_source(self: Any, condition):
        if (
            condition is None
            or condition.type not in {ASTType.BINARY_EXPRESSION, ASTType.LOGICAL_EXPRESSION}
            or len(condition.children) != 2
        ):
            return None
        left, right = condition.children
        if left.type != ASTType.IDENTIFIER:
            return None
        source_type = self._analysis["node_types"].get(id(left))
        right_type = self._analysis["node_types"].get(id(right))
        if (
            not isinstance(source_type, JunctionType)
            or isinstance(right_type, JunctionType)
            or any(isinstance(member, JunctionType) for member in source_type.members)
        ):
            return None
        operator = condition.value[1] if isinstance(condition.value, list) else condition.value
        operator = getattr(operator, "value", operator)
        if operator not in {"==", "!=", "<", "<=", ">", ">="}:
            return None
        return str(left.value), source_type

    def _emit_junction_view(self: Any, source, mask, *, keep_true: bool):
        pointer = ir.IntType(8).as_pointer()
        filter_function = self.module.globals.get("sigil_junction_filter") or ir.Function(
            self.module, ir.FunctionType(pointer, (pointer, pointer, ir.IntType(8))), name="sigil_junction_filter"
        )
        return self._builder.call(
            filter_function,
            (source, mask, ir.Constant(ir.IntType(8), int(keep_true))),
            name="junction_branch_view",
        )

    def _bind_junction_branch_view(self: Any, narrowing, branch, source, mask, *, keep_true: bool) -> None:
        name, semantic_type = narrowing
        name = branch.metadata.get("junction_view", name)
        filtered = self._emit_junction_view(source, mask, keep_true=keep_true)
        slot = self._entry_alloca(self._llvm_type(semantic_type), f"{name}_junction_view")
        self._builder.store(filtered, slot)
        self._locals[name] = slot
        self._local_semantic_types[name] = semantic_type
        self._junction_branch_view_slots = {**getattr(self, "_junction_branch_view_slots", {}), name: slot}
        self._track_managed_local(slot, semantic_type)
