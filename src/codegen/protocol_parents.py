"""Protocols that extend others: a witness points to the witnesses of its parents. Also calls through a type parameter."""

from __future__ import annotations

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.json_methods import JSON_STATIC
from src.analyzer.symbols import ClassSymbol, ProtocolSymbol
from src.analyzer.type_system.bounds import protocol_closure
from src.analyzer.type_parts import component_types
from src.analyzer.types import ClassType, GenericType, OptionType, SemanticType, TypeParameterType
from src.parser.schema import ASTNode


class ProtocolParentCodegenMixin:
    _protocols: dict[str, ProtocolSymbol]

    def _protocol_ancestors(self, kind: SemanticType) -> tuple[SemanticType, ...]:
        """Return every protocol that a protocol extends, in the order of its witness."""
        return protocol_closure(kind, self._protocols.get)[1:]

    def _parent_witnesses(self, protocol: ProtocolSymbol, implementation: SemanticType, layout_name: str) -> list:
        """Return pointers to the witnesses that the same class or record has for the parents."""
        if not protocol.parents:
            return []
        pointer = ir.IntType(8).as_pointer()
        witnesses = []
        for ancestor in self._protocol_ancestors(implementation):
            name = self._protocol_global_name(ancestor)  # type: ignore[attr-defined]
            globals_ = self._protocol_witness_globals  # type: ignore[attr-defined]
            witness = globals_.get((name, layout_name, self._protocol_instance_key(ancestor)))  # type: ignore[attr-defined]
            if witness is None:
                # The witness of a generic class has the bindings of its associated types in its key.
                matches = [
                    value for (found, layout, _), value in globals_.items() if (found, layout) == (name, layout_name)
                ]
                witness = matches[0] if len(matches) == 1 else None
            if witness is None:
                raise self._error(f"'{layout_name}' has no witness for the parent protocol '{ancestor}'")  # type: ignore[attr-defined]
            witnesses.append(witness.bitcast(pointer))
        return witnesses

    def _emit_parent_protocol_value(
        self, value: ir.Value, source: SemanticType, target: SemanticType, builder: ir.IRBuilder
    ) -> ir.Value:
        """Convert a protocol value to a protocol that its own extends: the data stays, the witness changes."""
        kind = self._protocol_llvm_type(target)  # type: ignore[attr-defined]
        data = builder.extract_value(value, 0, name="protocol_data")
        witness = builder.extract_value(value, 1, name="child_witness")
        parent = builder.call(self._parent_witness_function(source, target), (witness,), name="parent_witness")
        return builder.insert_value(builder.insert_value(ir.Constant(kind, None), data, 0), parent, 1)

    def _option_payload(self, value: ir.Value, source: OptionType, builder: ir.IRBuilder) -> ir.Value:
        """Read the payload of an option before a conversion.

        The payload of `None` is not initialized. A conversion to a parent protocol reads the witness, so it gets
        zeros there instead.
        """
        payload = builder.extract_value(value, 1, name="option_source_payload")
        parts = [part for part in component_types(source) if self._protocol_value_type(part)]  # type: ignore[attr-defined]
        if not any(self._protocol_ancestors(part) for part in parts):  # type: ignore[arg-type]
            return payload
        present = builder.extract_value(value, 0, name="option_source_present")
        return builder.select(present, payload, ir.Constant(payload.type, None), name="option_source_payload")

    def _held_protocol_value(self, value: ir.Value, source: SemanticType, target: SemanticType) -> ir.Value:
        """Convert the payload of an Option or Result to a protocol. The object keeps its owner."""
        if self._protocol_value_type(source):  # type: ignore[attr-defined]
            return self._emit_parent_protocol_value(value, source, target, self._builder)  # type: ignore[attr-defined]
        if not isinstance(source.base if isinstance(source, GenericType) else source, ClassType):
            return value
        builder = self._builder  # type: ignore[attr-defined]
        data = builder.bitcast(value, ir.IntType(8).as_pointer(), name="protocol_data")
        result = builder.insert_value(ir.Constant(self._protocol_llvm_type(target), None), data, 0)  # type: ignore[attr-defined]
        return builder.insert_value(result, self._junction_protocol_witness(source, target), 1)  # type: ignore[attr-defined]

    def _parent_witness_function(self, source: SemanticType, target: SemanticType) -> ir.Function:
        """Return the function that reads the witness of a parent. The payload of `None` has no witness to read."""
        name = f".sigil.protocol.parent.{self._protocol_instance_name(source)}.{self._protocol_instance_name(target)}"
        existing = self.module.globals.get(name)  # type: ignore[attr-defined]
        if isinstance(existing, ir.Function):
            return existing
        ancestors = self._protocol_ancestors(source)
        if target not in ancestors:
            raise self._error(f"Protocol '{source}' does not extend '{target}'")  # type: ignore[attr-defined]
        protocol = self._protocols[self._protocol_global_name(source)]  # type: ignore[attr-defined]
        slot = len(protocol.methods) + 2 * len(protocol.attributes) + ancestors.index(target)
        child_type = self._protocol_llvm_type(source).elements[1]  # type: ignore[attr-defined]
        parent_type = self._protocol_llvm_type(target).elements[1]  # type: ignore[attr-defined]
        function = ir.Function(self.module, ir.FunctionType(parent_type, (child_type,)), name=name)  # type: ignore[attr-defined]
        function.linkage = "private"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        witness = function.args[0]
        with builder.if_then(builder.icmp_unsigned("==", witness, ir.Constant(child_type, None)), likely=False):
            builder.ret(ir.Constant(parent_type, None))
        integer = ir.IntType(32)
        parent = builder.load(builder.gep(witness, [ir.Constant(integer, 0), ir.Constant(integer, slot)]))
        builder.ret(builder.bitcast(parent, parent_type))
        return function

    def _protocol_instance_name(self, kind: SemanticType) -> str:
        return self._protocol_instance_key(kind) or self._protocol_global_name(kind)  # type: ignore[attr-defined]

    def _emit_static_requirement(self, node: ASTNode) -> ir.Value:
        """Call `T.default()`: each specialization calls the static method of its own type, or that of the compiler."""
        call = node.children[0]
        kind = self._substitute_type(node.metadata["static_type"], self._type_substitutions)  # type: ignore[attr-defined]
        base = kind.base if isinstance(kind, GenericType) else kind
        symbol = self._class_symbol_by_name(base.name) if isinstance(base, ClassType) else None  # type: ignore[attr-defined]
        if not isinstance(symbol, ClassSymbol):
            if call.value in JSON_STATIC:
                return self._emit_from_json(node, call, kind)  # type: ignore[attr-defined]
            return self._emit_static_value(node, kind)  # type: ignore[attr-defined]
        owner_name = next(name for name in (symbol.name, *symbol.mro[1:]) if call.value in symbol.owner(name).methods)  # type: ignore[union-attr]
        owner = symbol.owner(owner_name)
        function = self._static_method_function(symbol, owner, call, owner_name)  # type: ignore[attr-defined]
        if not isinstance(function, ir.Function):
            raise self._error(f"Cannot lower unresolved static method '{call.value}'")  # type: ignore[attr-defined]
        arguments, temporaries = self._emit_call_arguments(  # type: ignore[attr-defined]
            call.children,
            call.metadata.get("bound_arguments"),
            call.metadata.get("bound_argument_names"),
            call.metadata.get("bound_argument_defaults"),
            argument_types=call.metadata.get("bound_argument_types"),
            source_indices=call.metadata.get("bound_argument_source_indices"),
            default_type_substitutions=call.metadata.get("default_type_substitutions"),
        )
        result = self._builder.call(function, arguments, name="static_requirement")  # type: ignore[attr-defined]
        self._release_call_temporaries(temporaries)  # type: ignore[attr-defined]
        return self._mark_owned_typeops_result(node, result)  # type: ignore[attr-defined]


def uses_self_argument(protocol: ProtocolSymbol) -> bool:
    """Report whether a method takes a second `Self`, whose class its witness identifies."""
    return any(
        isinstance(parameter, TypeParameterType) and parameter.name == "Self"
        for method in protocol.methods.values()
        for parameter in method.type.parameters[1:]  # type: ignore[attr-defined]
    )
