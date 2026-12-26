"""Materialize protocol symbols and witnesses chosen by the Sigil analyzer."""

from src.analyzer.symbols import FunctionSymbol, ProtocolSymbol, VariableSymbol, qualified_codegen_name
from src.analyzer.types import FunctionType, GenericType, ProtocolType, TypeParameterType
from src.frontend.analysis.packet import NativeUnsupported
from src.frontend.analysis.types import wire_type
from src.parser.schema import ASTType


def native_protocol_types(tables, types, namespace):
    names = {}
    for module, table in tables.items():
        for name, descriptor in table["protocols"].items():
            if name in table["prelude_protocols"]:
                continue
            if name in types:
                raise NativeUnsupported(f"the native packet does not distinguish protocol name {name!r} across modules")
            qualified = qualified_codegen_name(module if namespace else None, name)
            kind = ProtocolType(qualified, descriptor["parameters"])
            types[name] = types[qualified] = kind
            names[module, name] = kind
    return names


def register_protocols(module, table, body, types, names, scope):
    declarations = {node.value.name: node for node in body if node.type == ASTType.PROTOCOL_DECLARATION}
    protocols = {}
    for name, descriptor in table["protocols"].items():
        if name in table["prelude_protocols"]:
            continue
        kind = names[module, name]
        declaration = declarations[name]
        attributes = {
            attribute: VariableSymbol(attribute, wire_type(raw, types), is_mutable=True)
            for attribute, raw in descriptor["fields"].items()
        }
        entries = {
            child.value.fn.name: child for child in declaration.children if child.type == ASTType.PROTOCOL_METHOD
        }
        methods = {}
        for method, (returns, static, pure, parameters, raw_kinds, effects) in descriptor["methods"].items():
            kinds = tuple(wire_type(raw, types) for raw in raw_kinds)
            if not static:
                kinds = (TypeParameterType("Self"), *kinds)
                parameters = ("self", *parameters)
            signature = FunctionType(method, kinds, wire_type(returns, types), parameters, pure=pure, effects=effects)
            methods[method] = FunctionSymbol(
                method, signature, signature=signature, is_static=static, declaration=entries.get(method)
            )
        protocol = ProtocolSymbol(
            name,
            kind,
            codegen_name=kind.name,
            attributes=attributes,
            methods=methods,
            type_parameters=descriptor["parameters"],
            declaration=declaration,
            parents=tuple(wire_type(parent, types) for parent in descriptor["parents"]),
        )
        protocols[kind.name] = protocol
        scope.define(name, protocol)
        if name != kind.name:
            scope.define(kind.name, protocol)
    return protocols


def register_witnesses(tables, types, concrete_symbols):
    for table in tables.values():
        for concrete, requirement in table["witnesses"]:
            implementation = wire_type(requirement, types)
            base = implementation.base if isinstance(implementation, GenericType) else implementation
            owner = concrete_symbols.get(concrete.partition("[")[0])
            if owner is None or not isinstance(base, ProtocolType):
                raise NativeUnsupported(f"no protocol layout for {concrete!r} as {requirement!r}")
            owner.protocol_implementations[base.name] = implementation
            semantic = wire_type(concrete, types)
            if isinstance(semantic, GenericType):
                owner.partial_protocols.add(base.name)
                owner.protocol_specializations.setdefault(base.name, {})[semantic.arguments] = implementation
