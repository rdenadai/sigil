"""Assemble the LLVM input from the Sigil analyzer packet."""

from src.analyzer.result import AnalysisResult
from src.analyzer.static_values import static_signature
from src.analyzer.symbols import (
    CFunction,
    ClassSymbol,
    EffectSymbol,
    EnumSymbol,
    FunctionSymbol,
    RecordSymbol,
    SymbolTable,
    VariableSymbol,
    linkable_codegen_name,
    qualified_codegen_name,
)
from src.analyzer.types import (
    BOOL,
    BYTE,
    CALLABLE,
    CHAR,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    RangeType,
    RecordType,
    SemanticType,
    TaskType,
    TupleType,
)
from src.analyzer.types.substitution import substitute_type
from src.analyzer.unions import NarrowedSymbol
from src.frontend.analysis.classes import (
    bind_native_arguments,
    lower_static_fields,
    lower_static_projection,
    static_storage_nodes,
    native_class_callable,
    native_class_symbols,
)
from src.frontend.analysis.protocols import native_protocol_types, register_protocols, register_witnesses
from src.frontend.analysis.packet import MATRIX_MODULE, NativeUnsupported, unit_declarations, uses_only_matrix_error
from src.frontend.analysis.prelude import native_prelude_protocols
from src.frontend.analysis.types import PRIMITIVES, wire_type
from src.lexer import TokenAnnotationTypes, TokenOperator
from src.parser.constants import TYPE_DEFAULT_FACTORIES
from src.parser.schema import (
    ASTDeclaration,
    ASTFunctionDeclaration,
    ASTNode,
    ASTRecordField,
    ASTType,
)
from src.specialization.base_fields import displaced_fields
from src.specialization.graph import propagate_module_specializations


BUILTINS = {
    "print": NONE,
    "input": STRING,
    "Ok": CALLABLE,
    "Err": CALLABLE,
    "len": INT64,
    "range": RangeType(INT32),
    "iter": CALLABLE,
    "next": CALLABLE,
    "take": CALLABLE,
    "skip": CALLABLE,
    "to_list": CALLABLE,
    "abs": CALLABLE,
    "min": CALLABLE,
    "max": CALLABLE,
}


def native_codegen_analyses(graph, tables, wire_nodes):
    namespace = len(graph.modules) > 1 or graph.is_part
    definitions = {}
    bindings = {}
    result = {}
    types = dict(PRIMITIVES)
    protocol_types = native_protocol_types(tables, types, namespace)
    record_symbols = {}
    wire_records = {}
    records_by_module = {}
    enums_by_module = {}
    bodies = {}
    matrix_error_only = uses_only_matrix_error(graph)
    for name, table in tables.items():
        body = []
        for node in unit_declarations(graph.modules[name].ast):
            if (
                matrix_error_only
                and name == MATRIX_MODULE
                and node.type not in {ASTType.RECORD_DECLARATION, ASTType.ENUM_DECLARATION}
            ):
                continue
            if node.type == "TypeAliasDeclaration":
                continue
            if node.type == ASTType.ENUM_DECLARATION:
                node.metadata["variants"] = [child.value for child in node.children]
                body.extend(node.children)
                node.children = []
            body.append(node)
        bodies[name] = body
        declarations = {node.value: node for node in body if node.type == ASTType.RECORD_DECLARATION}
        records_by_module[name] = {}
        for wire_name, (local, parameters, _) in table["records"].items():
            if wire_name in table["prelude_records"]:
                if wire_name not in wire_records:
                    declaration = ASTNode(ASTType.RECORD_DECLARATION, local, metadata={"codegen_name": wire_name})
                    record = RecordSymbol(local, RecordType(wire_name), declaration=declaration, codegen_name=wire_name)
                    types[wire_name] = record.type
                    wire_records[wire_name] = record
                    record_symbols[wire_name] = record
                continue
            codegen_name = qualified_codegen_name(name if namespace else None, local.replace(".", "::"))
            declaration = declarations[local]
            declaration.metadata["codegen_name"] = codegen_name
            record = RecordSymbol(
                local,
                RecordType(codegen_name),
                type_parameters=parameters,
                declaration=declaration,
                codegen_name=codegen_name,
            )
            types[wire_name] = record.type
            wire_records[wire_name] = record
            record_symbols[codegen_name] = record
            records_by_module[name][local] = record
    for name, table in tables.items():
        enums_by_module[name] = {}
        declarations = {node.value: node for node in bodies[name] if node.type == ASTType.ENUM_DECLARATION}
        for wire_name, (local, variants) in table["enums"].items():
            codegen = qualified_codegen_name(name if namespace else None, local)
            symbol = EnumSymbol(
                local,
                SemanticType(local),
                declaration=declarations[local],
                codegen_name=codegen,
                type_parameters=table["enum_parameters"].get(wire_name, ()),
            )
            for variant, wire_record in variants:
                record = wire_records[wire_record]
                symbol.variants[variant] = record
                record.enum = symbol
            symbol.type = symbol.applied(())
            types[wire_name] = symbol.type
            enums_by_module[name][local] = symbol
    for table in tables.values():
        for wire_name, (_, _, fields) in table["records"].items():
            record = wire_records[wire_name]
            record.fields.update(
                {field: VariableSymbol(field, wire_type(kind, types)) for field, kind in fields.items()}
            )
            if wire_name in table["prelude_records"] and not record.declaration.children:
                record.declaration.children = [
                    ASTNode(ASTType.RECORD_FIELD, ASTRecordField(field, None)) for field in fields
                ]
    classes, classes_by_module, synthetic_types = native_class_symbols(tables, bodies, namespace, types)
    class_symbols = {symbol.codegen_name: symbol for symbol in classes.values()}
    prelude_protocols = native_prelude_protocols(tables, types, wire_records | classes)
    module_protocols = dict(prelude_protocols)
    for name, table in tables.items():
        unit = graph.modules[name]
        if (
            name.startswith("std.")
            and name not in {"std.formats.encoding", "std.numbers.math", "std.system.env"}
            and not (matrix_error_only and name == MATRIX_MODULE)
        ):
            raise NativeUnsupported(f"LLVM metadata for standard module {name!r} is unavailable")
        module_name = name if namespace else None
        symbols = {}
        for builtin, returns in BUILTINS.items():
            signature = (
                FunctionType(builtin, (), returns, effects=frozenset({"Blocking"}))
                if builtin == "input"
                else FunctionType(builtin, (CALLABLE,), returns)
            )
            symbols[builtin] = FunctionSymbol(builtin, signature, signature=signature, is_builtin=True)
        scope = SymbolTable()
        scope.symbols.update(symbols)
        scope.symbols.update(prelude_protocols)
        scope.symbols.update(record_symbols)
        scope.symbols.update(records_by_module[name])
        scope.symbols.update(enums_by_module[name])
        scope.symbols.update(classes_by_module[name])
        for effect, operations in table["effects"].items():
            effect_name = qualified_codegen_name(module_name, effect)
            symbol = EffectSymbol(
                effect,
                SemanticType(f"effect.{effect}"),
                codegen_name=effect_name,
                operations={
                    part: (tuple(wire_type(item, types) for item in params), wire_type(returns, types))
                    for part, (params, returns) in operations.items()
                },
            )
            scope.define(effect, symbol)
            scope.define(effect_name, symbol)
        declared = register_protocols(name, table, bodies[name], types, protocol_types, scope)
        module_protocols.update(declared)
        names = []
        for binding, scope_name, kind, mutable, owner in table["bindings"]:
            codegen_name = linkable_codegen_name(module_name, binding) if owner else None
            symbol = VariableSymbol(
                binding,
                wire_type(kind, types),
                is_mutable=mutable,
                is_const=not mutable,
                is_initialized=True,
                codegen_name=codegen_name,
            )
            names.append(symbol)
            if scope_name == "module":
                definitions[name, binding] = symbol
                scope.define(binding, symbol)
        bindings[name] = names
        for local, (intrinsic, parameters) in table["intrinsics"].items():
            returns, _, raw_types = table["functions"][local]
            kind = FunctionType(
                local, tuple(wire_type(item, types) for item in raw_types), wire_type(returns, types), parameters
            )
            native = FunctionSymbol(
                local,
                kind,
                signature=kind,
                codegen_name=qualified_codegen_name(name, local),
                native_intrinsic=intrinsic,
            )
            scope.define(local, native)
            definitions[name, local] = native
        body = lower_static_fields(bodies[name], table, classes, module_name, types, synthetic_types[name])
        for cls in classes_by_module[name].values():
            for symbol in cls.static_fields.values():
                scope.define(symbol.name, symbol)
        for declaration in body:
            if declaration.type == ASTType.TEST_DECLARATION:
                node = declaration.children[0]
                test_name = node.value.name
                if test_name not in table["tests"] or len(declaration.children) != 1:
                    raise NativeUnsupported(f"missing native test signature for {test_name!r}")
                index = table["tests"][test_name]
                codegen_name = linkable_codegen_name(module_name, f"test.{index}")
                returns, _, kinds = table["functions"][test_name]
                node.value.is_async = isinstance(wire_type(returns, types), TaskType)
                signature = FunctionType(
                    test_name,
                    tuple(wire_type(kind, types) for kind in kinds),
                    NONE,
                    tuple(parameter.name for parameter in node.value.params),
                )
                scope.define(
                    test_name,
                    FunctionSymbol(
                        test_name, signature, signature=signature, declaration=node, codegen_name=codegen_name
                    ),
                )
                continue
            node = declaration
            if node.type not in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION, ASTType.EXTERN_DECLARATION}:
                continue
            fn = node.value.name
            if fn not in table["functions"]:
                if node.type == ASTType.MAIN_DECLARATION and not node.children and not node.value.params:
                    returns, generic_count, params = "none", 0, ()
                else:
                    raise NativeUnsupported(f"no native signature for {fn!r}")
            else:
                returns, generic_count, params = table["functions"][fn]
            generic = table["function_parameters"].get(fn, ())
            if len(generic) != generic_count:
                raise NativeUnsupported(f"incomplete native generic signature for {fn!r}")
            main = node.type == ASTType.MAIN_DECLARATION
            if fn in table["generators"]:
                node.metadata["generator_element"] = wire_type(table["generators"][fn], types)
            if main:
                node.metadata["declared_return_type"] = wire_type(returns, types)
            defaults = tuple(param.default for param in node.value.params)
            effects = frozenset(qualified_codegen_name(module_name, effect) for effect in node.value.effects)
            if fn in table["blocking"]:
                effects |= {"Blocking"}
            kind = FunctionType(
                fn,
                tuple(wire_type(part, types) for part in params),
                INT32 if main else wire_type(returns, types),
                tuple(param.name for param in node.value.params),
                defaults,
                effects=effects,
                pure=node.value.is_pure,
            )
            codegen_name = "main" if main else linkable_codegen_name(module_name, fn)
            c_function = None
            if node.type == ASTType.EXTERN_DECLARATION or node.metadata.get("extern_abi") == "C":
                c_function = CFunction(
                    node.metadata.get("c_name", fn),
                    export=node.type != ASTType.EXTERN_DECLARATION,
                    variadic=bool(node.metadata.get("extern_variadic")),
                )
            symbol = FunctionSymbol(
                fn,
                kind,
                signature=kind,
                declaration=node,
                codegen_name=codegen_name,
                type_parameters=generic,
                c_function=c_function,
            )
            definitions[name, fn] = symbol
            scope.define(fn, symbol)
        result[name] = AnalysisResult(
            {
                **unit.ast,
                "body": body,
                "inherited_bodies": [],
                "uses_generators": bool(table["generators"])
                or any(item["generator_methods"] for item in table["classes"].values()),
                "module_record_symbols": record_symbols,
                "module_protocol_symbols": module_protocols,
                "module_class_symbols": class_symbols,
            },
            node_types=synthetic_types[name],
            symbols=scope.symbols,
            scopes=[scope],
            diagnostics=[],
        )

    register_witnesses(tables, types, wire_records | classes)
    storage_conversions = {}
    # Resolve every node before wiring defaults, which can belong to another module.
    for name, table in tables.items():
        analysis = result[name]
        nodes = wire_nodes[graph.modules[name].path]
        node_types = analysis["node_types"]
        for cls in classes_by_module[name].values():
            for field in cls.declaration.children:
                if field.type == ASTType.CLASS_ATTRIBUTE and field.children[0].token is None:
                    kind = cls.attributes[field.value.name].type
                    node_types[id(field.children[0])] = kind if isinstance(kind, OptionType) else NONE
        annotated = {}
        static_selectors = static_storage_nodes(nodes, table)
        converted_storage = storage_conversions.setdefault(name, {})
        for key, _, owner, reference, *_ in table["nodes"]:
            if owner not in {"@pipe-call", "@pipe-member"}:
                continue
            (pipe,) = nodes[key]
            if pipe.type != ASTType.PIPE_EXPRESSION or "pipe_member_call" in pipe.metadata:
                continue
            lhs, stage = pipe.children
            if owner == "@pipe-call":
                pipe.type, pipe.value, pipe.children = ASTType.CALL_EXPRESSION, reference, [lhs, *stage.children]
                nodes["CallExpression", *key[1:4], reference] = [pipe]
                continue
            member = stage
            while member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
                member = member.children[0]
            member.type, member.children = ASTType.CALL_EXPRESSION, [lhs, *member.children]
            token = member.token
            if token is None:
                raise NativeUnsupported("pipeline member is missing its source token")
            nodes["CallExpression", token.line, token.column, token.end_column, member.value] = [member]
            pipe.metadata["pipe_member_call"] = stage
        for key, kind, owner, reference, binding_index, variant, selects_member in table["nodes"]:
            matches = nodes.get(key, ())
            if key[0] in {"Parameter", "TypeAnnotation"} or owner == "@static-storage":
                continue
            if len(matches) != 1:
                raise NativeUnsupported(f"native node identity is ambiguous at {key[1]}:{key[2]} ({key[0]})")
            node = matches[0]
            semantic = wire_type(kind, types)
            if node.type == ASTType.RANGE_EXPRESSION and key[-1] == "..=":
                semantic = RangeType(semantic.element, inclusive=True)
            if node.type == ASTType.SET_LITERAL and isinstance(semantic, MapType) and not node.children:
                node.type = ASTType.MAP_LITERAL
            if node.type == ASTType.LAMBDA_EXPRESSION and isinstance(semantic, FunctionType):
                semantic = FunctionType(
                    semantic.name,
                    semantic.parameters,
                    semantic.returns,
                    tuple(param.name for param in node.value.params),
                )
            if node.type == ASTType.TYPE_PATTERN or selects_member:
                node.metadata["union_select"] = semantic
            elif node.type == ASTType.NONE_LITERAL and isinstance(semantic, OptionType):
                node.metadata["option_absent"] = True
            if variant and not owner.startswith("@"):
                if not isinstance(semantic, EnumType):
                    raise ValueError(f"native variant {variant!r} has no enum type")
                if key[0] == "ClassMemberAccess":
                    node.type = ASTType.RECORD_LITERAL
                    node.value = f"{semantic.symbol.name}.{variant}"
                    node.children = []
                    node.metadata["without_fields"] = True
                elif key[0] in {"IdentifierPattern", "BareStructPattern", "StructPattern"}:
                    node.type = ASTType.STRUCT_PATTERN
                    node.metadata["enum_variant"] = variant
            if owner == "@closed-result":
                node_types[id(node)] = semantic
                annotated[id(node)] = node
                continue
            if owner == "@junction-number":
                node_types[id(node)] = semantic
                if reference:
                    node.metadata["folded_integer"] = int(reference)
                annotated[id(node)] = node
                continue
            if owner == "@junction-retag":
                node_types[id(node)] = semantic
                node.metadata["junction_resolved_member_types"] = wire_type(reference, types).elements
                annotated[id(node)] = node
                continue
            if owner in {"@iterator-conversion", "@storage-conversion"}:
                converted_storage[id(node)] = (node, semantic, wire_type(reference, types))
                annotated[id(node)] = node
                continue
            old = node_types.setdefault(id(node), semantic)
            if old != semantic:
                raise NativeUnsupported(f"conflicting inferred types at {key[1]}:{key[2]}")
            annotated[id(node)] = node
            if binding_index >= 0:
                symbol = bindings[name][binding_index]
                if key[0] == "ClassMemberAccess":
                    attribute = (
                        "resolved_receiver_symbol" if symbol.codegen_name is not None else "resolved_local_receiver"
                    )
                else:
                    attribute = (
                        "declared_symbol"
                        if key[0] in {"VariableDeclaration", "ConstantDeclaration"}
                        else "resolved_symbol"
                    )
                if owner == "@narrowed" or (owner == "@field-target" and variant):
                    node.metadata[attribute] = NarrowedSymbol(
                        symbol.name,
                        wire_type(variant, types) if variant else semantic,
                        is_mutable=symbol.is_mutable,
                        is_const=symbol.is_const,
                        is_initialized=True,
                        codegen_name=symbol.codegen_name,
                        original=symbol,
                    )
                else:
                    node.metadata[attribute] = symbol
                if attribute == "declared_symbol" and (
                    node.value.name == "_" or symbol.name.startswith(".sigil.block.")
                ):
                    node.value.name = symbol.name
                elif symbol.name.startswith(".sigil.block.") and node.type in {
                    ASTType.IDENTIFIER,
                    ASTType.CALL_EXPRESSION,
                    ASTType.CLASS_MEMBER_ACCESS,
                }:
                    node.value = symbol.name
                if attribute == "declared_symbol" and len(node.children) == 1 and node.children[0].token is None:
                    scalar_defaults = {
                        INT8: TokenAnnotationTypes.INT8,
                        INT32: TokenAnnotationTypes.INT32,
                        INT64: TokenAnnotationTypes.INT64,
                        FLOAT32: TokenAnnotationTypes.FLOAT32,
                        FLOAT64: TokenAnnotationTypes.FLOAT64,
                        BOOL: TokenAnnotationTypes.BOOL,
                        BYTE: TokenAnnotationTypes.BYTE,
                        STRING: TokenAnnotationTypes.STRING,
                    }
                    annotation = scalar_defaults.get(semantic)
                    if annotation is not None:
                        initializer = TYPE_DEFAULT_FACTORIES[annotation]()
                        node.children = [initializer]
                        node_types[id(initializer)] = semantic
                if symbol.codegen_name is not None and attribute == "resolved_symbol":
                    node.metadata["codegen_name"] = symbol.codegen_name
                if node.type == ASTType.CALL_EXPRESSION and isinstance(symbol.type, FunctionType):
                    node.metadata.update(bound_argument_types=symbol.type.parameters, is_builtin_call=False)
            if owner == "@narrowed":
                continue
            if owner == "@field-target":
                member = node.children[0]
                if member.children:
                    receiver = ASTNode(node.type, node.value, node.children, node.token, dict(node.metadata))
                    parent = member
                    while parent.children[0].children:
                        parent = parent.children[0]
                    member = parent.children[0]
                    parent.children = []
                else:
                    symbol = node.metadata.get("resolved_local_receiver") or node.metadata["resolved_receiver_symbol"]
                    receiver = ASTNode(
                        ASTType.IDENTIFIER, node.value, token=node.token, metadata={"resolved_symbol": symbol}
                    )
                node_types[id(receiver)] = wire_type(reference, types)
                node.value = f".sigil.native.field.{key[1]}.{key[2]}"
                node.children = [member]
                node.metadata = {"junction_receiver_expression": receiver}
            elif owner == "@static-field":
                symbol = classes[reference].static_fields[variant]
                node.metadata.update(resolved_symbol=symbol, codegen_name=symbol.codegen_name, module_member=True)
            elif owner in {"@static-chain", "@static-target"}:
                symbol = classes[reference].static_fields[variant]
                lower_static_projection(node, symbol, static_selectors, node_types, target=owner == "@static-target")
            elif owner == "@alias-cast":
                node.type = ASTType.CAST_EXPRESSION
                node.value = TokenAnnotationTypes(reference.upper())
            elif owner == "@type-test":
                node.metadata["union_select"] = wire_type(reference, types)
                if node.type == ASTType.LOGICAL_EXPRESSION:
                    node.type = ASTType.TYPE_TEST
                    node.value = "is not" if node.value == "is not" else "is"
                    node.children = node.children[:1]
            elif owner in {"@effect-operation", "@effect-clause"}:
                module_name = name if namespace else None
                node.metadata["resolved_effect"] = qualified_codegen_name(module_name, reference)
            elif owner == "@bound-method":
                node.metadata["resolved_method_owner"] = reference
                node.metadata["bound_argument_types"] = wire_type(variant, types).elements
            elif owner == "@generator-cursor":
                node.metadata["generator_cursor"] = True
            elif owner == "@yield-source":
                node.metadata["yield_from_element"] = wire_type(reference, types)
            elif owner == "@builtin-spread":
                for argument in node.children:
                    if argument.type == ASTType.SPREAD_EXPRESSION:
                        argument.metadata["spread_items"] = tuple(argument.children[0].children)
                node.metadata["builtin_spread_arguments"] = tuple(
                    element
                    for child in node.children
                    for element in (child.children[0].children if child.type == ASTType.SPREAD_EXPRESSION else (child,))
                )
            elif owner == "@assert-comparison":
                node.metadata["assert_comparison"] = ASTNode(
                    ASTType.LOGICAL_EXPRESSION, TokenOperator(reference), node.children, node.token
                )
            elif owner == "@c-pointer-constructor":
                if key[0] == "IndexedCall":
                    node.value = "ptr"
                    node.metadata.pop("junction_callable_receiver_expression", None)
                node.metadata["c_pointer_constructor"] = True
            elif owner == "@protocol-method":
                receiver = wire_type(reference, types)
                base = receiver.base if isinstance(receiver, GenericType) else receiver
                protocol = module_protocols[base.name]
                method = protocol.methods[str(node.value)]
                node.metadata["resolved_method_owner"] = protocol.name
                substitutions = {"Self": receiver}
                signature = substitute_type(method.type, substitutions)
                node.metadata["specialized_signature"] = signature
                node.metadata["default_type_substitutions"] = substitutions
                node.metadata["native_callable_signature"] = FunctionType(
                    signature.name,
                    signature.parameters[1:],
                    signature.returns,
                    signature.parameter_names[1:],
                    signature.defaults[1:],
                    signature.effects,
                )
            elif owner in {"@provided-hash", "@provided-equals"}:
                receiver = wire_type(reference, types)
                if owner == "@provided-hash" and len(node.children) == 1:
                    operand = node.children[0]
                    call = ASTNode(ASTType.CALL_EXPRESSION, "hash", [], node.token, {"provided_method": receiver})
                    node.type = ASTType.CLASS_MEMBER_ACCESS
                    node.value = f"__hash_receiver_{node.token.line}_{node.token.column}"
                    node.children = [call]
                    node.metadata["junction_receiver_expression"] = operand
                    node_types[id(call)] = semantic
                else:
                    node.metadata["provided_method"] = receiver
                    if owner == "@provided-equals":
                        node.metadata["native_callable_signature"] = FunctionType(
                            "equals", (receiver,), BOOL, ("other",)
                        )
            elif owner == "@bound-equality":
                parameters = wire_type(variant, types).elements
                names = ("other",) if parameters else ()
                node.metadata["native_callable_signature"] = FunctionType(str(node.value), parameters, semantic, names)
            elif owner == "@task-builtin":
                node.metadata.update(task_builtin=reference, is_builtin_call=True)
            elif owner == "@junction-call":
                node.metadata["junction_distributed_arguments"] = tuple(map(int, reference.split(",")))
                node.metadata["junction_result_mode"] = semantic.mode
            elif owner == "@junction-tags":
                roles = wire_type(reference, types)
                node.metadata["junction_resolved_member_types"] = roles.elements
            elif owner == "@class-text":
                node.metadata["native_effectful_text"] = True
            elif owner == "@template":
                node.metadata["native_template"] = True
            elif owner == "@provided-text":
                node.metadata["provided_method"] = wire_type(reference, types)
            elif owner == "@bound-static":
                if node.type == ASTType.CALL_EXPRESSION:
                    requirement = wire_type(reference, types)
                    base = requirement.base if isinstance(requirement, GenericType) else requirement
                    protocol_symbol = module_protocols[base.name]
                    substitutions = (
                        dict(zip(base.type_parameters, requirement.arguments, strict=True))
                        if isinstance(requirement, GenericType)
                        else {}
                    )
                    receiver = wire_type(variant, types)
                    substitutions["Self"] = receiver
                    signature = substitute_type(protocol_symbol.methods[str(node.value)].type, substitutions)
                    node.metadata.update(
                        receiver_type=receiver,
                        specialized_signature=signature,
                        native_callable_signature=signature,
                        default_type_substitutions=substitutions,
                    )
                else:
                    node.metadata["static_type"] = wire_type(reference, types)
            elif owner == "@primitive-static":
                kind = wire_type(reference, types)
                if node.type == ASTType.CALL_EXPRESSION:
                    node.metadata["native_callable_signature"] = static_signature(kind, str(node.value))
                else:
                    node.metadata["static_type"] = kind
            elif owner == "@text-member":
                receiver = wire_type(reference, types)
                family = "float" if receiver in {FLOAT32, FLOAT64} else reference
                node.metadata.update(builtin_receiver=receiver, builtin_member=f"{family}.{node.value}")
                if variant:
                    if variant == "slice-tail":
                        fallback = ASTNode(ASTType.INTEGER_LITERAL, "9223372036854775807", token=node.token)
                        kind = INT64
                    else:
                        fallback = ASTNode(ASTType.CHAR_LITERAL, " ", token=node.token)
                        kind = CHAR
                    node.children.append(fallback)
                    node_types[id(fallback)] = kind
            elif owner == "@collection":
                receiver = wire_type(reference, types)
                family = (
                    "collection"
                    if isinstance(receiver, CollectionType)
                    else "array"
                    if isinstance(receiver, ArrayType)
                    else "map"
                )
                node.metadata.update(builtin_receiver=receiver, builtin_member=f"{family}.{node.value}")
                if variant in {"contains-key", "contains-value"}:
                    node.metadata["map_contains_by"] = variant.removeprefix("contains-")
                    node.children = node.children[:1]
                elif variant == "absent-fallback":
                    fallback = ASTNode(ASTType.NONE_LITERAL, token=node.token, metadata={"option_absent": True})
                    node.children.append(fallback)
                    node_types[id(fallback)] = semantic
                elif variant == "sort":
                    key, descending = None, None
                    for argument in node.children:
                        if argument.type == ASTType.NAMED_ARGUMENT:
                            if argument.value == "by":
                                key = argument.children[0]
                            else:
                                descending = argument.children[0]
                        elif key is None:
                            key = argument
                        else:
                            descending = argument
                    if descending is None:
                        descending = ASTNode(ASTType.BOOLEAN_LITERAL, "false", token=node.token)
                        node_types[id(descending)] = BOOL
                    node.metadata["bound_arguments"] = [descending] if key is None else [key, descending]
            elif owner == "@static-receiver":
                node.metadata["static_class_symbol"] = classes[reference]
                member = node.children[0]
                while member.type == ASTType.CLASS_MEMBER_ACCESS:
                    member = member.children[0]
                node.children = [member]
            elif owner in {"@blocking-input", "@pipe-call", "@pipe-member"}:
                pass
            elif owner.startswith("@"):
                native_class_callable(node, semantic, owner, reference, variant, classes, types)
            elif owner:
                symbol = definitions.get((owner, reference))
                if symbol is None:
                    raise NativeUnsupported(f"no LLVM symbol for {owner}.{reference}")
                if key[0] == "IndexedCall":
                    node.value = reference
                    node.metadata.pop("junction_callable_receiver_expression", None)
                node.metadata.update(resolved_symbol=symbol, codegen_name=symbol.codegen_name)
                if owner != name:
                    analysis["symbols"][symbol.codegen_name] = symbol
        analysis.typed_nodes.update(annotated)
    for name, table in tables.items():
        analysis = result[name]
        nodes = wire_nodes[graph.modules[name].path]
        for key, positions in table["placements"]:
            (node,) = nodes[key]
            signature = node.metadata.get("native_callable_signature")
            if signature is None:
                signature = node.metadata["resolved_symbol"].type
            bind_native_arguments(
                node,
                positions,
                signature.parameter_names,
                signature.parameters,
                signature.defaults,
                result,
                analysis["node_types"],
            )
        for key, arguments, positions, parameters, substitutions in table["specialized_calls"]:
            (node,) = nodes[key]
            original = node.metadata.get("native_callable_signature")
            if original is None:
                original = node.metadata["resolved_symbol"].type
            returns = analysis["node_types"][id(node)]
            kinds = tuple(wire_type(kind, types) for kind in parameters)
            specialized = FunctionType(
                original.name,
                kinds,
                returns,
                original.parameter_names,
                original.defaults,
                effects=original.effects,
                default_effects=original.default_effects,
                pure=original.pure,
            )
            node.metadata["specialized_signature"] = specialized
            node.metadata["resolved_type_arguments"] = tuple(wire_type(kind, types) for kind in arguments)
            node.metadata["default_type_substitutions"] = {
                key: wire_type(kind, types) for key, kind in substitutions.items()
            }
            bind_native_arguments(
                node, positions, original.parameter_names, kinds, original.defaults, result, analysis["node_types"]
            )
        for key, arguments in table["parent_calls"]:
            (node,) = nodes[key]
            positions = tuple(position for position, _, _, _ in arguments)
            names = tuple(parameter for _, parameter, _, _ in arguments)
            kinds = tuple(wire_type(kind, types) for _, _, kind, _ in arguments)
            defaults = []
            for position, parameter, _, owner in arguments:
                default = None
                if position < 0:
                    signature = classes[owner].methods["new"].type
                    default = signature.defaults[signature.parameter_names.index(parameter)]
                defaults.append(default)
            bind_native_arguments(node, positions, names, kinds, defaults, result, analysis["node_types"])
        for node in list(analysis.typed_nodes.values()):
            if node.metadata.get("native_template"):
                for index, part in enumerate(node.children):
                    kind = analysis["node_types"][id(part)]
                    base = kind.base if isinstance(kind, GenericType) else kind
                    if isinstance(base, ClassType) or (kind in PRIMITIVES.values() and not isinstance(kind, TupleType)):
                        continue
                    converted = ASTNode(ASTType.CAST_EXPRESSION, TokenAnnotationTypes.STRING, [part], part.token)
                    analysis["node_types"][id(converted)] = STRING
                    node.children[index] = converted
            held = node.metadata.get("junction_receiver_expression")
            if held is not None:
                kind = analysis["node_types"][id(held)]
                node.metadata.update(junction_receiver_type=kind, receiver_type=kind, scalar_temporary_receiver=True)
            if node.type == ASTType.CLASS_MEMBER_ACCESS and node.children:
                member = node.children[0]
                receiver = member.metadata.get("receiver_class")
                if receiver is not None:
                    cls = class_symbols[receiver]
                    owner = cls.owner(member.metadata["resolved_method_owner"])
                    if owner.methods[str(member.value)].is_static:
                        node.metadata["static_class_symbol"] = cls
            symbol = node.metadata.get("resolved_symbol")
            if node.type == ASTType.CLASS_MEMBER_ACCESS and symbol is not None:
                if isinstance(symbol, (ClassSymbol, FunctionSymbol)):
                    member = node.children[0]
                    while member.type == ASTType.CLASS_MEMBER_ACCESS:
                        member = member.children[0]
                    node.type, node.value, node.children = ASTType.CALL_EXPRESSION, member.value, member.children
                    node.metadata.update(
                        {
                            key: value
                            for key, value in member.metadata.items()
                            if key.startswith("bound_argument")
                            or key in {"specialized_signature", "resolved_type_arguments", "default_type_substitutions"}
                        }
                    )
                elif isinstance(symbol, VariableSymbol) and not node.metadata.get("module_member"):
                    node.type, node.value, node.children = ASTType.IDENTIFIER, symbol.name, []
            if node.type == ASTType.CALL_EXPRESSION:
                if (
                    any(child.type == ASTType.NAMED_ARGUMENT for child in node.children)
                    and "bound_arguments" not in node.metadata
                ):
                    raise NativeUnsupported("missing native named argument bindings")
                if isinstance(symbol, FunctionSymbol) and not symbol.is_builtin:
                    parameters = symbol.type.parameters
                    if symbol.c_function is not None and symbol.c_function.variadic:
                        extras = tuple(node_types[id(argument)] for argument in node.children[len(parameters) :])
                        node.metadata["bound_argument_types"] = parameters + extras
                    else:
                        node.metadata.setdefault("bound_argument_types", parameters)
                    if symbol.type.effects:
                        node.metadata.update(callee_effects=symbol.type.effects, performed_effects=symbol.type.effects)
                if node.value in BUILTINS and symbol is None:
                    node.metadata.update(resolved_symbol=analysis["symbols"][node.value], is_builtin_call=True)
        for node in list(analysis.typed_nodes.values()):
            if node.metadata.pop("native_effectful_text", False):
                operand = ASTNode(node.type, node.value, node.children, node.token, node.metadata)
                analysis.typed_nodes[id(operand)] = operand
                node_types[id(operand)] = node_types[id(node)]
                node.type, node.value, node.children, node.metadata = ASTType.STRING_TEMPLATE, None, [operand], {}
                node_types[id(node)] = STRING
        for target, widened, original_type in storage_conversions[name].values():
            original = ASTNode(target.type, target.value, target.children, target.token, target.metadata)
            analysis.typed_nodes[id(original)] = original
            node_types[id(original)] = original_type
            node_types[id(target)] = widened
            target.type = ASTType.CAST_EXPRESSION
            target.value = None
            target.children = [original]
            target.metadata = {"implicit_conversion": True}
        for node in analysis["body"]:
            if node.type == ASTType.DESTRUCTURING_DECLARATION:
                pending = [node.children[1]]
                names = []
                while pending:
                    leaf = pending.pop()
                    if leaf.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN} and leaf.value != "_":
                        names.append(str(leaf.value))
                    pending.extend(reversed(leaf.children))
                node.metadata["destructuring_names"] = tuple(names)
            if isinstance(node.value, (ASTFunctionDeclaration, ASTDeclaration)) and node.value.name in table["exports"]:
                node.metadata["is_exported"] = True
    if classes or any(isinstance(symbol, FunctionSymbol) and symbol.type_parameters for symbol in definitions.values()):
        displaced = displaced_fields(classes.values())
        for module, analysis in result.items():
            graph.modules[module].ast["body"] = analysis["body"]
            analysis["displaced_fields"] = displaced
        propagate_module_specializations(graph, result)
        by_codegen_name = {}
        for module, owned in classes_by_module.items():
            requested = result[module].get("module_class_specializations", {})
            for local_name, cls in owned.items():
                if cls.type_parameters and local_name in requested:
                    by_codegen_name[cls.unique_name] = requested[local_name]
        for analysis in result.values():
            visible = analysis.setdefault("module_class_specializations", {})
            for qualified, specializations in by_codegen_name.items():
                visible.setdefault(qualified, set()).update(specializations)
    return result
