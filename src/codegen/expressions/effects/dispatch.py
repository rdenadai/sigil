"""Statically bounded dispatch for effectful callable values."""

from src.analyzer.symbols import ClassSymbol, EffectSymbol, RecordSymbol
from src.analyzer.types import ClassType, EnumType, FunctionType, GenericType, RecordType
from src.parser.schema import ASTNode, ASTType


class EffectDispatchCodegenMixin:
    def _effect_symbol(self, name):
        symbol = self._analysis["symbols"].get(name)
        if isinstance(symbol, EffectSymbol):
            return symbol
        return next(
            (
                candidate
                for candidate in self._analysis["symbols"].values()
                if isinstance(candidate, EffectSymbol) and (candidate.codegen_name or candidate.name) == name
            ),
            None,
        )

    def _stringable_owner(self, kind):
        """Return the class in the MRO of `kind` that defines `to_string`, and that method."""
        kind = kind.base if isinstance(kind, GenericType) else kind
        symbol = self._class_symbol_by_name(kind.name) if isinstance(kind, ClassType) else None
        owner_name = self._method_owner(kind.name, "to_string") if isinstance(symbol, ClassSymbol) else None
        owner = self._class_mro_symbol(symbol, owner_name) if owner_name is not None else None
        return (owner, owner.methods["to_string"]) if isinstance(owner, ClassSymbol) else (None, None)

    def _function_has_indirect_effect(self, node: ASTNode) -> bool:
        pending = list(node.children)
        while pending:
            child = pending.pop()
            if not isinstance(child, ASTNode) or child.type in {
                ASTType.FUNCTION_DECLARATION,
                ASTType.LAMBDA_EXPRESSION,
            }:
                continue
            if child.type == ASTType.STRING_TEMPLATE:
                for piece in child.children:
                    _, method = self._stringable_owner(self._node_semantic_type(piece))  # type: ignore[attr-defined]
                    if method is not None and method.type.effects - {"Blocking"}:
                        return True
            if child.type == ASTType.RECORD_LITERAL:
                kind = self._node_semantic_type(child)  # type: ignore[attr-defined]
                name = (
                    kind.base.name
                    if isinstance(kind, GenericType)
                    else kind.name
                    if isinstance(kind, RecordType)
                    else None
                )
                record = (
                    kind.symbol.variants[str(child.value).rpartition(".")[2]]
                    if isinstance(kind, EnumType)
                    else self._analysis["symbols"].get(name)
                )
                supplied = {str(field.value) for field in child.children}
                if isinstance(record, RecordSymbol) and any(
                    field.initializer_effects - {"Blocking"}
                    for field_name, field in record.fields.items()
                    if field_name not in supplied
                ):
                    return True
            if child.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
                if (
                    child.type == ASTType.CALL_EXPRESSION
                    and child.value in {"reduce", "each"}
                    and child.children
                    and self._is_builtin_call(child.value, child)
                ):
                    callback = self._node_semantic_type(child.children[-1])  # type: ignore[attr-defined]
                    if isinstance(callback, FunctionType) and callback.effects - {"Blocking"}:
                        return True
                symbol = child.metadata.get("resolved_symbol")
                if (
                    child.type == ASTType.CALL_EXPRESSION
                    and isinstance(symbol, ClassSymbol)
                    and self._constructor_effects(symbol) - {"Blocking"}  # type: ignore[attr-defined]
                ):
                    # This may run for an open body, where the class has no constructor to look at yet.
                    return True
                signature = (
                    self._runtime_cps_method_signature(child)
                    if child.type == ASTType.CLASS_MEMBER_ACCESS
                    else child.metadata.get("specialized_signature") or getattr(symbol, "type", None)
                )
                if isinstance(signature, FunctionType) and signature.effects - {"Blocking"}:
                    return True
                # A method the lookup cannot see must still reach continuation lowering, which rejects what it
                # cannot lower, instead of a plain body that drops the effect.
                if (
                    child.type == ASTType.CLASS_MEMBER_ACCESS
                    and signature is None
                    and self._analyzed_member_effects(child)
                ):
                    return True
                omitted = child.metadata.get("bound_argument_defaults", ())
                default_effects = signature.default_effects if isinstance(signature, FunctionType) else ()
                if isinstance(signature, FunctionType) and signature.parameter_names[:1] == ("self",):
                    default_effects = default_effects[1:]
                if isinstance(signature, FunctionType) and any(
                    used and effects - {"Blocking"} for used, effects in zip(omitted, default_effects, strict=False)
                ):
                    return True
            pending.extend(child.children)
            pending.append(child.metadata.get("junction_receiver_expression"))
            if isinstance(child.value, ASTNode):
                pending.append(child.value)
            elif isinstance(child.value, (list, tuple)):
                pending.extend(value for value in child.value if isinstance(value, ASTNode))
        return False

    def _analyzed_member_effects(self, node: ASTNode) -> frozenset[str]:
        """Return the effects the analyzer resolved for a class method call."""
        member = node.children[0] if node.children else None
        if member is None or member.type != ASTType.CALL_EXPRESSION or not member.metadata.get("resolved_method_owner"):
            return frozenset()
        owner = self._method_owner_symbol(member)  # type: ignore[attr-defined]
        method = owner.methods.get(str(member.value)) if isinstance(owner, ClassSymbol) else None
        signature = member.metadata.get("specialized_signature") or getattr(method, "type", None)
        return signature.effects - {"Blocking"} if isinstance(signature, FunctionType) else frozenset()
