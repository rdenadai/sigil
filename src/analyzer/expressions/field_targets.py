"""Fields of values other than a local as the target of an assignment, as in `a.b.c := 1` or `make().n += 1`."""

from __future__ import annotations

from typing import Any

from src.analyzer.symbols import ClassSymbol, ModuleSymbol, Symbol, VariableSymbol
from src.analyzer.types import GenericType, JunctionType
from src.analyzer.walk import executed_nodes
from src.parser.schema import ASTNode, ASTType


class FieldTargetAnalyzerMixin:
    _field_target_count: int

    def _hold_field_receiver(self: Any, target: ASTNode, value_node: ASTNode | None = None) -> None:
        """Rewrite `a.b.c` as the field `c` of the expression `a.b`, which code generation evaluates once."""
        if target.type != ASTType.CLASS_MEMBER_ACCESS:
            return
        chain = [target]
        while chain[-1].type == ASTType.CLASS_MEMBER_ACCESS and chain[-1].children:
            chain.append(chain[-1].children[0])
        if chain[-1].type != ASTType.CLASS_MEMBER_ACCESS:
            return
        # The first names can lead to a value through modules and a class; `value` is the index of that value.
        value = 0
        symbol: Symbol | None = None
        if "junction_receiver_expression" not in target.metadata:
            symbol = self.current_scope.lookup(str(target.value))
            while isinstance(symbol, ModuleSymbol) and value + 1 < len(chain):
                value += 1
                symbol = symbol.members.get(str(chain[value].value))
            if isinstance(symbol, ClassSymbol) and target.value != "self":
                value += 1
            elif value == 0 and isinstance(getattr(symbol, "type", None), JunctionType):
                # A junction writes the whole path in each of its members.
                return
        fields = len(chain) - 1 - value
        # Code generation finds a local by its name, which must still hold the same object after the assigned value
        # runs. It finds the variable of a module only by an expression.
        is_local = (
            value == 0
            and getattr(symbol, "codegen_name", None) is None
            and not any(
                item.type == ASTType.ASSIGNMENT_EXPRESSION and item.children[0].value == target.value
                for item in executed_nodes([value_node])
            )
        )
        if fields < 1 or fields == 1 and is_local:
            return
        split = len(chain) - 1
        if "junction_receiver_expression" not in target.metadata:
            # A field that holds a junction writes the rest of the path in each of the junction's members.
            types = self._field_chain_types(target)[1:split]
            split = next((index for index, kind in enumerate(types, 2) if isinstance(kind, JunctionType)), split)
        holder = None
        for node in reversed(chain[:split]):
            holder = ASTNode(node.type, node.value, [holder] if holder else [], node.token, dict(node.metadata))
        if split == 1 and holder is not None and "junction_receiver_expression" not in holder.metadata:
            holder.type = ASTType.IDENTIFIER
        self._field_target_count += 1
        target.value = f".sigil.field.receiver.{self._field_target_count}"
        target.children = [chain[split]]
        target.metadata = {"junction_receiver_expression": holder}

    def _field_receiver(self: Any, target: ASTNode) -> Symbol | None:
        """Return the variable that holds the assigned field, or stand in for it when an expression holds it."""
        receiver = target.metadata.get("junction_receiver_expression")
        if receiver is None:
            return self.current_scope.lookup(str(target.value))
        return VariableSymbol(
            str(target.value), self._node_type(receiver), is_mutable=self._is_mutable_holder(receiver)
        )

    def _is_mutable_holder(self: Any, receiver: ASTNode) -> bool:
        """Report whether the field that a member access reads can be assigned."""
        if receiver.type != ASTType.CLASS_MEMBER_ACCESS or not receiver.children:
            return True
        owner = receiver
        while owner.children[0].children:
            owner = owner.children[0]
        kind = owner.metadata.get("receiver_type")
        if kind is None:
            symbol = self.current_scope.lookup(str(owner.value))
            kind = getattr(symbol, "type", None)
        name = getattr(kind.base if isinstance(kind, GenericType) else kind, "name", None)
        holder = self.current_scope.lookup(name) or self._lookup_symbol_by_codegen_name(name) if name else None
        field = self._find_attribute(holder, str(owner.children[0].value)) if isinstance(holder, ClassSymbol) else None
        return field is None or field.is_mutable
