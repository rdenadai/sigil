"""Decode the native semantic protocol and expose source declarations."""

from src.analyzer.schema import SemanticError
from src.frontend.ast import decode
from src.frontend.process import NativeFrontendError
from src.module_graph import attach_filename
from src.parser.schema import ASTType
from src.specialization.nodes import walk_protected_nodes

NATIVE_SCHEMA = "sigil-native-analysis/1"


class NativeUnsupported(NativeFrontendError):
    """The native frontend has no complete result for this input yet."""


MATRIX_MODULE = "std.numbers.matrix"


def uses_only_matrix_error(graph) -> bool:
    imports = [
        node
        for unit in graph.modules.values()
        for node in unit.ast.get("body", ())
        if node.type == ASTType.IMPORT_STATEMENT and node.value == MATRIX_MODULE
    ]
    return bool(imports) and all(
        len(node.children) == 1 and node.children[0].value == ("MatrixError", ".MatrixError") for node in imports
    )


def matrix_error_source(unit, content: bytes) -> bytes:
    declarations = list(unit_declarations(unit.ast))
    types = {ASTType.RECORD_DECLARATION, ASTType.ENUM_DECLARATION}
    first_function = next((node for node in declarations if node.type == ASTType.FUNCTION_DECLARATION), None)
    if first_function is None or not all(
        node.type in types if node.token.line < first_function.token.line else node.type == ASTType.FUNCTION_DECLARATION
        for node in declarations
    ):
        raise NativeUnsupported("matrix error declarations are not a separate prelude")
    return b"".join(content.splitlines(keepends=True)[: first_function.token.line - 1])


def require_no_checks(graph) -> None:
    """Reject contracts and refinement types: this mode does not lower their checks, and must not drop one."""
    for unit in graph.modules.values():
        for node in walk_protected_nodes(unit.ast.get("body", [])):
            if node.type != ASTType.REFINEMENT_DECLARATION and not node.metadata.get("contract"):
                continue
            line = node.token.line if node.token else 0
            raise NativeUnsupported(
                f"{unit.filename}:{line}: contracts and refinement types are not supported with "
                "SIGIL_NATIVE_FRONTEND, which would drop their checks. Unset it, or use the native compiler."
            )


def native_tables(graph, packet):
    lines = iter(packet.splitlines())
    if next(lines, "") != NATIVE_SCHEMA:
        raise ValueError("invalid native module analysis version")
    tables = {}
    for name in graph.initialization_order:
        unit = graph.modules[name]
        if next(lines, "") != f"MODULE\t{name}":
            raise ValueError(f"missing native analysis for {unit.filename}")
        table = {
            "protocols": {},
            "witnesses": [],
            "prelude_protocols": set(),
            "prelude_witnesses": [],
            "effects": {},
            "intrinsics": {},
            "blocking": set(),
            "generators": {},
            "tests": {},
            "functions": {},
            "bindings": [],
            "nodes": [],
            "placements": [],
            "exports": set(),
            "records": {},
            "prelude_records": set(),
            "enums": {},
            "enum_parameters": {},
            "classes": {},
            "parent_calls": [],
            "specialized_calls": [],
            "function_parameters": {},
        }
        errors = []
        unsupported = None
        for row in lines:
            operation, *fields = row.split("\t")
            if operation == "END":
                break
            if operation == "SEMANTIC":
                line, column, code, message, *details = fields
                note, help_text = map(decode, details[:2] or ("", ""))
                end_column = int(details[2]) if len(details) > 2 else 0
                errors.append(
                    SemanticError(
                        decode(message),
                        int(line) or None,
                        int(column) or None,
                        code=code,
                        note=note or None,
                        help=help_text or None,
                        end_line=(int(line) or None) if end_column else None,
                        end_column=end_column or None,
                    )
                )
            elif operation == "UNSUPPORTED":
                unsupported = ":".join(fields)
            elif operation == "FUNCTION":
                fn, returns, generics, *parameters = fields
                table["functions"][decode(fn)] = (decode(returns), int(generics), tuple(map(decode, parameters)))
            elif operation == "BLOCKING":
                (local,) = map(decode, fields)
                table["blocking"].add(local)
            elif operation == "GENERATOR":
                local, element = map(decode, fields)
                table["generators"][local] = element
            elif operation == "TEST":
                local, index = fields
                table["tests"][decode(local)] = int(index)
            elif operation == "INTRINSIC":
                local, implementation, *parameters = map(decode, fields)
                table["intrinsics"][local] = implementation, tuple(parameters)
            elif operation == "FUNCTION_PARAMETERS":
                function, *generics = map(decode, fields)
                table["function_parameters"][function] = tuple(generics)
            elif operation == "EFFECT":
                (effect,) = map(decode, fields)
                table["effects"][effect] = {}
            elif operation == "EFFECT_OPERATION":
                effect, operation_name, returns, *parameters = map(decode, fields)
                table["effects"][effect][operation_name] = parameters, returns
            elif operation in {"PROTOCOL", "QUALIFIED_PROTOCOL", "PRELUDE_PROTOCOL"}:
                identity, *parameters = map(decode, fields)
                local = parameters.pop(0) if operation == "QUALIFIED_PROTOCOL" else identity
                table["protocols"][identity] = {
                    "local": local,
                    "parameters": tuple(parameters),
                    "fields": {},
                    "methods": {},
                    "parents": [],
                }
                if operation == "PRELUDE_PROTOCOL":
                    table["prelude_protocols"].add(identity)
            elif operation == "PRELUDE_WITNESS":
                concrete, requirement = map(decode, fields)
                table["prelude_witnesses"].append((concrete, requirement))
            elif operation == "PROTOCOL_PARENT":
                local, parent = map(decode, fields)
                table["protocols"][local]["parents"].append(parent)
            elif operation == "PROTOCOL_WITNESS":
                concrete, requirement = map(decode, fields)
                table["witnesses"].append((concrete, requirement))
            elif operation == "PROTOCOL_FIELD":
                local, attribute, kind = map(decode, fields)
                table["protocols"][local]["fields"][attribute] = kind
            elif operation == "PROTOCOL_METHOD":
                local, method, returns = map(decode, fields[:3])
                dispatch, purity, *requirements = fields[3:]
                table["protocols"][local]["methods"][method] = (
                    returns,
                    dispatch == "static",
                    purity == "pure",
                    tuple(map(decode, requirements[::2])),
                    tuple(map(decode, requirements[1::2])),
                    frozenset({"Blocking"}) if purity == "blocking" else frozenset(),
                )
            elif operation in {"RECORD", "PRELUDE_RECORD"}:
                local, qualified, *parameters = map(decode, fields)
                table["records"][qualified] = (local, tuple(parameters), {})
                if operation == "PRELUDE_RECORD":
                    table["prelude_records"].add(qualified)
            elif operation == "CLASS":
                local, qualified, bases, *order = map(decode, fields)
                count = int(bases)
                table["classes"][qualified] = {
                    "local": local,
                    "bases": order[:count],
                    "order": order[count:],
                    "fields": {},
                    "methods": {},
                    "static_fields": {},
                    "blocking_methods": set(),
                    "generator_methods": {},
                    "derived_methods": {},
                }
            elif operation == "CLASS_BASE_TYPES":
                qualified, *bases = map(decode, fields)
                table["classes"][qualified]["base_types"] = bases
            elif operation == "CLASS_PARAMETERS":
                qualified, flag, *parameters = fields
                table["classes"][decode(qualified)].update(
                    parameters=tuple(map(decode, parameters)),
                    abstract=flag == "abstract",
                    method_parameters={},
                )
            elif operation == "METHOD_DERIVED":
                qualified, method, protocol, override, *members = map(decode, fields)
                table["classes"][qualified]["derived_methods"][method] = (protocol, override == "override", members)
            elif operation == "METHOD_GENERATOR":
                qualified, method, element = map(decode, fields)
                table["classes"][qualified]["generator_methods"][method] = element
            elif operation == "METHOD_BLOCKING":
                qualified, method = map(decode, fields)
                table["classes"][qualified]["blocking_methods"].add(method)
            elif operation == "METHOD_PARAMETERS":
                qualified, method, flag, *parameters = fields
                table["classes"][decode(qualified)]["method_parameters"][decode(method)] = (
                    tuple(map(decode, parameters)),
                    flag == "abstract",
                )
            elif operation == "CLASS_FIELD":
                qualified, field, kind, default, mutability, visibility = map(decode, fields)
                table["classes"][qualified]["fields"][field] = (
                    kind,
                    default == "default",
                    mutability == "mutable",
                    visibility == "public",
                )
            elif operation == "CLASS_STATIC":
                qualified, field, kind, placement, mutability, visibility = map(decode, fields)
                table["classes"][qualified]["static_fields"][field] = (
                    kind,
                    placement == "eager",
                    mutability == "mutable",
                    visibility == "public",
                )
            elif operation == "CLASS_METHOD":
                qualified, method, returns, dispatch, visibility, receiver, provenance, *parameters = map(
                    decode, fields
                )
                names, kinds = tuple(parameters[::2]), tuple(parameters[1::2])
                table["classes"][qualified]["methods"][method] = (
                    returns,
                    dispatch == "static",
                    visibility == "public",
                    receiver == "explicit-self",
                    provenance == "inherited",
                    names,
                    kinds,
                )
            elif operation == "ENUM":
                local, qualified, *variants = map(decode, fields)
                table["enums"][qualified] = (local, tuple(zip(variants[::2], variants[1::2], strict=True)))
            elif operation == "ENUM_PARAMETERS":
                qualified, *parameters = map(decode, fields)
                table["enum_parameters"][qualified] = tuple(parameters)
            elif operation == "FIELD":
                qualified, field, kind = map(decode, fields)
                table["records"][qualified][2][field] = kind
            elif operation == "BINDING":
                binding, scope, kind, mutable, owner = fields
                table["bindings"].append(
                    (decode(binding), decode(scope), decode(kind), mutable == "mutable", decode(owner))
                )
            elif operation == "NODE":
                kind, line, column, end, name_hex, semantic, owner, target, binding, *extra = fields
                key = kind, int(line), int(column), int(end), decode(name_hex)
                variant = decode(extra[0]) if extra else ""
                selects_member = len(extra) > 1 and extra[1] == "selects-member"
                table["nodes"].append(
                    (key, decode(semantic), decode(owner), decode(target), int(binding), variant, selects_member)
                )
            elif operation == "SPECIALIZED_CALL":
                kind, line, column, end, name_hex, nargs, nparams, *parts = fields
                key = kind, int(line), int(column), int(end), decode(name_hex)
                count = int(nargs)
                arguments = tuple(map(decode, parts[:count]))
                limit = count + 2 * int(nparams)
                positions = tuple(map(int, parts[count:limit:2]))
                parameters = tuple(map(decode, parts[count + 1 : limit : 2]))
                bindings = dict(zip(map(decode, parts[limit::2]), map(decode, parts[limit + 1 :: 2]), strict=True))
                table["specialized_calls"].append((key, arguments, positions, parameters, bindings))
            elif operation in {"PLACEMENT", "SUPER_PLACEMENT"}:
                kind, line, column, end, name_hex, *positions = fields
                key = kind, int(line), int(column), int(end), decode(name_hex)
                if operation == "SUPER_PLACEMENT":
                    arguments = tuple(
                        (int(i), decode(n), decode(t), decode(owner))
                        for i, n, t, owner in zip(
                            positions[::4], positions[1::4], positions[2::4], positions[3::4], strict=True
                        )
                    )
                    table["parent_calls"].append((key, arguments))
                else:
                    table["placements"].append((key, tuple(map(int, positions))))
            elif operation == "EXPORT":
                table["exports"].add(decode(fields[0]))
            else:
                raise ValueError(f"unknown native analysis record {operation!r}")
        else:
            raise ValueError(f"incomplete native analysis for {unit.filename}")
        if errors:
            group = ExceptionGroup("Native semantic analysis failed", errors)
            attach_filename(group, unit.filename)
            raise group
        if unsupported:
            raise NativeUnsupported(f"{unit.filename}:{unsupported}: semantic feature outside the native analyzer")
        tables[name] = table
    if next(lines, None) is not None:
        raise ValueError("trailing records in native module analysis")
    return tables


def unit_declarations(ast):
    for node in ast["body"]:
        if node.type == ASTType.EXPORT_DECLARATION and node.children and node.children[0].type != ASTType.IDENTIFIER:
            yield node.children[0]
        elif node.type not in {ASTType.IMPORT_STATEMENT, ASTType.MODULE_DECLARATION, ASTType.EXPORT_DECLARATION}:
            yield node
