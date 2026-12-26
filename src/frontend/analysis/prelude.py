"""Read prelude protocol layouts and implementations from the semantic packet."""

from src.analyzer.symbols import FunctionSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.types import FunctionType, ProtocolType, TypeParameterType
from src.frontend.analysis.types import wire_type


def native_prelude_protocols(tables, types, concrete_symbols):
    protocols = {}
    for table in tables.values():
        for name, descriptor in table["protocols"].items():
            if name not in table["prelude_protocols"] or name in protocols:
                continue
            kind = types.setdefault(name, ProtocolType(name))
            local = name.rsplit("___", 1)[1]
            attributes = {
                field: VariableSymbol(field, wire_type(raw, types), is_mutable=True)
                for field, raw in descriptor["fields"].items()
            }
            methods = {}
            for method, (returns, _, pure, names, raw_parameters, effects) in descriptor["methods"].items():
                parameters = (TypeParameterType("Self"), *(wire_type(raw, types) for raw in raw_parameters))
                signature = FunctionType(
                    method, parameters, wire_type(returns, types), ("self", *names), pure=pure, effects=effects
                )
                methods[method] = FunctionSymbol(method, signature, signature=signature)
            protocols[name] = ProtocolSymbol(
                local, kind, codegen_name=name, attributes=attributes, methods=methods, parents=()
            )
    for table in tables.values():
        for concrete, requirement in table["prelude_witnesses"]:
            concrete_symbols[concrete].protocol_implementations[requirement] = protocols[requirement].type
    return protocols
