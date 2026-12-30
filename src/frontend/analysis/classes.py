"""Read the class layouts emitted by the Sigil analyzer."""

from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    VariableSymbol,
    linkable_codegen_name,
    qualified_codegen_name,
)
from src.analyzer.types import (
    NONE,
    ClassType,
    FunctionType,
    GenericType,
    OptionType,
    TypeParameterType,
)
from src.frontend.analysis.packet import NativeUnsupported
from src.frontend.analysis.types import wire_type
from src.lexer import TokenAnnotationTypes
from src.parser.schema import ASTClassMethod, ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue


def inherited_constructor(symbol, parameters, kinds, public, synthetic_types):
    token = symbol.declaration.token
    passed = [ASTNode(ASTType.IDENTIFIER, name, token=token) for name in parameters]
    for node, kind in zip(passed, kinds, strict=True):
        synthetic_types[id(node)] = kind
    arguments = [
        ASTNode(ASTType.NAMED_ARGUMENT, name, [node], token) for name, node in zip(parameters, passed, strict=True)
    ]
    constructor = ASTNode(
        ASTType.CALL_EXPRESSION,
        "super",
        arguments,
        token,
        {
            "bound_arguments": tuple(passed),
            "bound_argument_names": parameters,
            "bound_argument_types": kinds,
            "bound_argument_defaults": (False,) * len(parameters),
            "bound_argument_source_indices": tuple(range(len(parameters))),
        },
    )
    synthetic_types[id(constructor)] = NONE
    params = [
        ASTTypeValue(
            name,
            TokenAnnotationTypes.OBJECT,
            declared_type=ASTNode(ASTType.IDENTIFIER, kind, token=token),
            has_annotation=True,
        )
        for name, kind in zip(parameters, kinds, strict=True)
    ]
    function = ASTFunctionDeclaration("new", params, TokenAnnotationTypes.NONE)
    method = ASTClassMethod(function, is_static=False, is_pub=public)
    return ASTNode(
        ASTType.CLASS_METHOD, method, [constructor] if parameters else [], token, {"implicit_constructor": True}
    )


def native_class_symbols(tables, bodies, namespaced, types):
    classes = {}
    by_module = {}
    synthetic_types = {module: {} for module in tables}
    for module, table in tables.items():
        declarations = {node.value: node for node in bodies[module] if node.type == ASTType.CLASS_DECLARATION}
        by_module[module] = {}
        for qualified, data in table["classes"].items():
            local = data["local"]
            codegen = qualified_codegen_name(module if namespaced else None, local)
            symbol = ClassSymbol(
                local,
                ClassType(codegen),
                declaration=declarations[local],
                codegen_name=codegen,
                type_parameters=data["parameters"],
                is_abstract=data["abstract"],
            )
            classes[qualified] = symbol
            by_module[module][local] = symbol
            types[qualified] = symbol.type
    for module, table in tables.items():
        for qualified, data in table["classes"].items():
            symbol = classes[qualified]
            ancestors = [classes[owner] for owner in data["order"][1:]]
            declared_names = symbol.declaration.metadata["bases"]
            aliases = {
                classes[owner].unique_name: alias for owner, alias in zip(data["bases"], declared_names, strict=True)
            }
            taken = {symbol.name, *aliases.values()}
            for owner in ancestors:
                if owner.unique_name not in aliases:
                    alias = owner.unique_name if owner.name in taken else owner.name
                    aliases[owner.unique_name] = alias
                    taken.add(alias)
            symbol.base_symbols = {aliases[owner.unique_name]: owner for owner in ancestors}
            symbol.mro = (symbol.name, *symbol.base_symbols)
            symbol.bases = declared_names
            symbol.base_types = tuple(wire_type(kind, types) for kind in data["base_types"])
            symbol.base_substitutions = tuple(
                dict(zip(classes[owner].type_parameters, kind.arguments, strict=True))
                if isinstance(kind, GenericType)
                else {}
                for owner, kind in zip(data["bases"], symbol.base_types, strict=True)
            )
            object.__setattr__(symbol.type, "bases", tuple(owner.type.name for owner in ancestors))
            for field, (kind, initialized, mutable, public) in data["fields"].items():
                symbol.attributes[field] = VariableSymbol(
                    field,
                    wire_type(kind, types),
                    is_initialized=initialized,
                    is_mutable=mutable,
                    is_const=not mutable,
                    is_pub=public,
                )
            declarations = {
                node.value.fn.name: node for node in symbol.declaration.children if node.type == ASTType.CLASS_METHOD
            }
            for name, (returns, static, public, explicit_self, inherited, parameters, raw_types) in data[
                "methods"
            ].items():
                kinds = tuple(wire_type(kind, types) for kind in raw_types)
                if name in data["derived_methods"]:
                    # Only the compatibility adapter needs a Python AST. The
                    # native analyzer determines the methods and field order.
                    from src.analyzer.classes.derive import _written

                    protocol, override, members = data["derived_methods"][name]
                    declaration = _written(name, symbol.name, members, symbol.declaration.token, overrides=override)
                    if declaration.metadata["derived"] != protocol:
                        raise NativeUnsupported(f"inconsistent native derive for {symbol.name}.{name}")
                    symbol.declaration.children.append(declaration)
                elif inherited:
                    declaration = inherited_constructor(symbol, parameters, kinds, public, synthetic_types[module])
                    symbol.declaration.children.append(declaration)
                else:
                    declaration = declarations[name]
                if name in data["generator_methods"]:
                    declaration.metadata["generator_element"] = wire_type(data["generator_methods"][name], types)
                params = declaration.value.fn.params
                if explicit_self:
                    receiver = symbol.type
                    if symbol.type_parameters:
                        receiver = GenericType(receiver, tuple(map(TypeParameterType, symbol.type_parameters)))
                    kinds = (receiver, *kinds)
                    parameters = ("self", *parameters)
                if tuple(param.name for param in params) != parameters:
                    raise NativeUnsupported(f"inconsistent native signature for {symbol.name}.{name}")
                signature = FunctionType(
                    name,
                    kinds,
                    wire_type(returns, types),
                    parameters,
                    tuple(p.default for p in params),
                    effects=frozenset({"Blocking"}) if name in data["blocking_methods"] else frozenset(),
                    pure=declaration.value.fn.is_pure,
                )
                generic, abstract = data["method_parameters"][name]
                declaration.value.fn.type_parameters = generic
                symbol.methods[name] = FunctionSymbol(
                    name,
                    signature,
                    signature=signature,
                    is_static=static,
                    is_pub=public,
                    declaration=declaration,
                    type_parameters=generic,
                    is_abstract=abstract,
                )
    return classes, by_module, synthetic_types


def lower_static_fields(body, table, classes, module, types, node_types):
    placements = {}
    eager = []
    for qualified, data in table["classes"].items():
        symbol = classes[qualified]
        fields = data["static_fields"]
        if not fields:
            continue
        declaration = symbol.declaration
        members = []
        placed = placements.setdefault(id(declaration), [])
        for field in declaration.children:
            if field.type != ASTType.CLASS_ATTRIBUTE or field.value.name not in fields:
                members.append(field)
                continue
            descriptor = field.value
            kind, early, mutable, public = fields[descriptor.name]
            semantic = wire_type(kind, types)
            name = f"{symbol.name}.{descriptor.name}"
            global_symbol = VariableSymbol(
                name,
                semantic,
                codegen_name=linkable_codegen_name(module, name),
                is_mutable=mutable,
                is_const=not mutable,
                is_pub=public,
                is_initialized=True,
            )
            symbol.static_fields[descriptor.name] = global_symbol
            value = field.children[0]
            if value.type == ASTType.NONE_LITERAL and isinstance(semantic, OptionType):
                value.metadata["option_absent"] = True
                node_types[id(value)] = semantic
            variable = ASTNode(
                ASTType.VARIABLE_DECLARATION if mutable else ASTType.CONSTANT_DECLARATION,
                ASTDeclaration(name, descriptor.attr_type, descriptor.type_name, descriptor.declared_type),
                [value],
                field.token,
                {"declared_symbol": global_symbol, "static_field": True},
            )
            node_types[id(variable)] = semantic
            (eager if early else placed).append(variable)
        declaration.children = members
    return eager + [item for node in body for item in (node, *placements.get(id(node), ()))]


def static_storage_nodes(nodes, table):
    return {id(nodes[key][0]) for key, _, owner, *_ in table["nodes"] if owner == "@static-storage"}


def lower_static_projection(node, symbol, selectors, node_types, *, target):
    member = node.children[0]
    while id(member) not in selectors:
        member = member.children[0]
    holder = ASTNode(
        ASTType.IDENTIFIER,
        symbol.name,
        token=member.token,
        metadata={"resolved_symbol": symbol, "codegen_name": symbol.codegen_name},
    )
    node_types[id(holder)] = symbol.type
    member = member.children[0]
    while target and member.children:
        selected = ASTNode(member.type, member.value, token=member.token, metadata=dict(member.metadata))
        access = ASTNode(
            ASTType.CLASS_MEMBER_ACCESS,
            f".sigil.static.part.{member.token.line}.{member.token.column}",
            [selected],
            member.token,
            {
                "junction_receiver_expression": holder,
                "receiver_type": node_types[id(holder)],
                "scalar_temporary_receiver": True,
            },
        )
        node_types[id(access)] = node_types[id(member)]
        holder = access
        member = member.children[0]
    node.value = f".sigil.static.{node.token.line}.{node.token.column}"
    node.children = [member]
    node.metadata = {"junction_receiver_expression": holder}


def native_class_callable(node, semantic, dispatch, target, receiver_name, classes, types):
    cls = classes[target]
    if dispatch == "@new":
        indexed = node.metadata.pop("junction_callable_receiver_expression", None)
        if indexed is not None:
            node.value = indexed.children[0].value
        node.metadata.update(resolved_symbol=cls, codegen_name=cls.codegen_name)
        method = cls.methods.get("new")
        signature = method.type if method is not None else FunctionType("new", (), semantic)
        if signature.parameter_names[:1] == ("self",):
            signature = FunctionType(
                signature.name,
                signature.parameters[1:],
                signature.returns,
                signature.parameter_names[1:],
                signature.defaults[1:],
                effects=signature.effects,
                default_effects=signature.default_effects[1:],
                pure=signature.pure,
            )
        node.metadata["specialized_signature"] = signature
    else:
        receiver = classes[receiver_name.partition("[")[0]]
        receiver_type = wire_type(receiver_name, types)
        method = cls.methods[node.value]
        signature = method.type
        if signature.parameter_names[:1] == ("self",):
            signature = FunctionType(
                signature.name,
                signature.parameters[1:],
                signature.returns,
                signature.parameter_names[1:],
                signature.defaults[1:],
                effects=signature.effects,
                default_effects=signature.default_effects[1:],
                pure=signature.pure,
            )
        node.metadata["resolved_method_owner"] = receiver.name_of_base(cls)
        if dispatch == "@super":
            node.metadata["super_class"] = receiver.unique_name
        else:
            node.metadata.update(receiver_class=receiver.unique_name, receiver_type=receiver_type)
            if method.is_static and isinstance(receiver_type, GenericType):
                node.metadata["static_receiver"] = receiver_type
            roots = receiver.method_roots(str(node.value))
            if len(roots) == 1 and not method.is_static:
                node.metadata["virtual_slot_root"] = roots[0].unique_name
    node.metadata["native_callable_signature"] = signature
    node.metadata["bound_argument_types"] = signature.parameters


def bind_native_arguments(node, positions, names, types, defaults, analyses, node_types):
    arguments = []
    for index, position in enumerate(positions):
        value = defaults[index] if position < 0 else node.children[position]
        if value is None:
            raise NativeUnsupported(f"no parameter value for {names[index]!r}")
        if value.type == ASTType.NAMED_ARGUMENT:
            value = value.children[0]
        arguments.append(value)
        if position < 0:
            for provider in analyses.values():
                pending = [value]
                while pending:
                    child = pending.pop()
                    inferred = provider["node_types"].get(id(child))
                    if inferred is not None:
                        node_types.setdefault(id(child), inferred)
                    pending.extend(child.children)
    node.metadata.update(
        bound_arguments=tuple(arguments),
        bound_argument_defaults=tuple(p < 0 for p in positions),
        bound_argument_names=names,
        bound_argument_types=types,
        bound_argument_source_indices=tuple(p for p in positions if p >= 0),
    )
