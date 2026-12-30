"""Read prelude protocol layouts and implementations from the semantic packet."""

from src.analyzer.symbols import FunctionSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.types import FunctionType, ProtocolType, TypeParameterType
from src.frontend.analysis.types import wire_type


def native_prelude_protocols(tables, types, concrete_symbols):
    descriptors = {
        name: descriptor
        for table in tables.values()
        for name, descriptor in table["protocols"].items()
        if name in table["prelude_protocols"]
    }
    for name, descriptor in descriptors.items():
        types.setdefault(name, ProtocolType(name, descriptor["parameters"]))
    protocols = {}
    for name, descriptor in descriptors.items():
        module, _, local = name.rpartition("___")
        if not module or not local:
            raise ValueError(f"expected a qualified prelude protocol name, got {name!r}")
        attributes = {
            field: VariableSymbol(field, wire_type(raw, types), is_mutable=True)
            for field, raw in descriptor["fields"].items()
        }
        methods = {}
        for method, (returns, static, pure, names, raw_parameters, effects) in descriptor["methods"].items():
            parameters = tuple(wire_type(raw, types) for raw in raw_parameters)
            if not static:
                parameters = (TypeParameterType("Self"), *parameters)
                names = ("self", *names)
            signature = FunctionType(method, parameters, wire_type(returns, types), names, pure=pure, effects=effects)
            methods[method] = FunctionSymbol(method, signature, signature=signature, is_static=static)
        protocols[name] = ProtocolSymbol(
            local,
            types[name],
            codegen_name=name,
            attributes=attributes,
            methods=methods,
            type_parameters=descriptor["parameters"],
            parents=tuple(wire_type(parent, types) for parent in descriptor["parents"]),
        )
    for table in tables.values():
        for concrete, requirement in table["prelude_witnesses"]:
            concrete_symbols[concrete].protocol_implementations[requirement] = protocols[requirement].type
    return protocols
