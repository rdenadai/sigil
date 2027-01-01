"""Translate the native parser packet to the AST shared by the compiler."""

from dataclasses import replace
from typing import Any, cast

from src.lexer import Token, TokenAnnotationTypes
from src.lexer.scanners import (
    decode_integer_literal,
    match_float_literal,
    split_custom_numeric_literal,
)
from src.lexer.token import TokenLiteral, TokenType
from src.parser.constants import COLLECTION_ANNOTATIONS, TYPE_DEFAULT_FACTORIES, TYPE_PARSE
from src.parser.generics import type_text
from src.parser.properties import generator_function
from src.parser.schema import (
    ASTClassAttribute,
    ASTClassMethod,
    ASTDeclaration,
    ASTFunctionDeclaration,
    ASTNode,
    ASTProtocolAssociatedType,
    ASTProtocolDeclaration,
    ASTProtocolField,
    ASTProtocolMethod,
    ASTRecordField,
    ASTType,
    ASTTypeValue,
)

TOKEN_KINDS = {str(item): item for variant in TokenType.__subclasses__() for item in variant}


def decode(text: str) -> str:
    return bytes.fromhex(text).decode("utf-8")


def source_span(source_lines, first, last):
    lines = source_lines[first.line - 1 : last.line]
    lines[-1] = lines[-1][: last.end_column - 1]
    lines[0] = lines[0][first.column - 1 :]
    return " ".join(line.strip() for line in lines)


def decode_program(filename: str, packet: str, wire_nodes=None) -> tuple[bytes, dict]:
    lines = packet.split("\n")
    source = bytes.fromhex(lines[0])
    count, *flags = lines[1].split("\t")
    expected = int(count)
    if flags and (len(flags) != 2 or any(flag not in {"0", "1"} for flag in flags)):
        raise ValueError("invalid parser source flags")
    parsed: list[tuple[ASTNode, int]] = []
    for line in lines[2:]:
        if not line:
            continue
        kind, value, token_kind, spelling, row, first, last, count = line.split("\t")
        token = Token(filename, int(row), int(first), TOKEN_KINDS[token_kind], decode(spelling), int(last))
        parsed.append((ASTNode(kind, decode(value), token=token), int(count)))

    pending: list[ASTNode] = []
    for node, length in reversed(parsed):
        if length < 0 or length > len(pending):
            raise ValueError("invalid AST child count")
        for _ in range(length):
            node.children.append(pending.pop())
        if wire_nodes is not None:
            token = node.token
            key = node.type, token.line, token.column, token.end_column, node.value
        adapted = adapt(node)
        if wire_nodes is not None:
            wire_nodes.setdefault(key, []).append(adapted)
        pending.append(adapted)
    if len(pending) != expected:
        raise ValueError("invalid AST root count")
    program: dict[str, Any] = {"type": ASTType.PROGRAM, "body": unwrap_unsafe(pending[::-1])}
    source_lines = source.decode("utf-8").splitlines()
    contracts = []
    open_nodes: list[tuple[ASTNode, int]] = []
    for node, length in parsed:
        if open_nodes:
            parent, remaining = open_nodes[-1]
            open_nodes[-1] = (parent, remaining - 1)
        open_nodes.append((node, length))
        while open_nodes and open_nodes[-1][1] == 0:
            finished, _ = open_nodes.pop()
            if finished.metadata.get("contract") and finished.type in {
                ASTType.FUNCTION_DECLARATION,
                ASTType.MAIN_DECLARATION,
                ASTType.RECORD_DECLARATION,
            }:
                contracts.append(finished)
    for node, _ in parsed:
        if node.metadata.get("contract") and node.type in (ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT):
            program["loop_contracts"] = True
        if "_source_end" in node.metadata:
            first = node.metadata.pop("_source_start", node.token)
            last = node.metadata.pop("_source_end")
            node.metadata["source_text"] = source_span(source_lines, first, last)
        if "_pattern_span" in node.metadata:
            first, last = node.metadata.pop("_pattern_span")
            node.metadata["pattern_text"] = source_span(source_lines, first, last)
    if contracts:
        program["contracts"] = contracts
    if flags:
        matrix_name, refinement_error = (flag == "1" for flag in flags)
    else:
        # Older bootstrap binaries only sent the tree.
        matrix_name = any(
            node.token is not None and node.token.type == "IDENTIFIER" and node.token.value == "Matrix"
            for node, _ in parsed
        )
        refinement_error = any(node.token is not None and node.token.value == "RefinementError" for node, _ in parsed)
    if matrix_name or any(node.type == ASTType.MATRIX_LITERAL for node, _ in parsed):
        program["uses_matrix"] = True
    if refinement_error:
        program["names_refinement_error"] = True
    if any(node.type == ASTType.COMPTIME_EXPRESSION for node, _ in parsed):
        program["uses_comptime"] = True
    return source, program


def annotation_kind(node: ASTNode | None) -> tuple[TokenAnnotationTypes, str | None]:
    if node is None:
        return TokenAnnotationTypes.NONE, None
    if node.token.type == "SELF_TYPE":
        return TokenAnnotationTypes.OBJECT, node.token.value
    if node.token.type in {"ANY", "ALL"}:
        return TokenAnnotationTypes.OBJECT, None
    if node.token.type == "{":
        return TokenAnnotationTypes.OBJECT, node.value
    if node.token.type in {"IDENTIFIER", "UNION"}:
        return TokenAnnotationTypes.OBJECT, node.token.value if node.token.type == "UNION" else node.value
    return TokenAnnotationTypes(node.value), None


def type_tree(part: ASTNode) -> ASTNode:
    """Translate a type tree without depending on the host recursion limit."""
    root, children = _type_node(part)
    pending: list[tuple[ASTNode, list[ASTNode] | None]] = [(root, children)]
    while pending:
        parent, args = pending.pop()
        if args is None:
            parent.value = " & ".join(map(type_text, parent.children))
            continue
        if parent.type == ASTType.BOUND_LIST:
            # Render the bound after its argument trees have been populated.
            pending.append((parent, None))
        for arg in args:
            child, nested = _type_node(arg)
            parent.children.append(child)
            if nested:
                pending.append((child, nested))
    return root


def _type_node(part: ASTNode) -> tuple[ASTNode, list[ASTNode]]:
    if part.type == "BoundTypes":
        return ASTNode(ASTType.BOUND_LIST, "", token=part.token), part.children
    if part.type in {"TypeNamedArgument", "TypeRowField"}:
        tag = ASTType.NAMED_ARGUMENT if part.type == "TypeNamedArgument" else ASTType.ROW_FIELD
        return ASTNode(tag, part.value, token=part.token), part.children
    if part.type == "ArrayLength":
        return part.children[0], []

    children = part.children
    metadata = {}
    if part.token.type == "{":
        kind = ASTType.ROW_TYPE
        tail = children[-1] if children and children[-1].type == "RowTail" else None
        if tail is not None:
            children = children[:-1]
        value = part.value
        metadata = {"open": tail is not None, "tail": (tail.value or None) if tail else None}
    else:
        if part.token.type in {"ANY", "ALL"}:
            kind = ASTType.JUNCTION_TYPE
        else:
            kind = ASTType.GENERIC_TYPE if children else ASTType.IDENTIFIER
        if part.token.type in {"SELF_TYPE", "UNION"}:
            value = part.token.value
        elif part.token.type == "IDENTIFIER":
            value = part.value
        else:
            value = part.token.type
        if children and children[-1].type == "EffectList":
            clause = children[-1]
            children = children[:-1]
            metadata["effects"] = tuple(effect.value for effect in clause.children)
            if clause.value == "explicit" and not clause.children:
                metadata["pure"] = True
        if children and children[0].type == "EmptyTypeArguments":
            children = []
    return ASTNode(kind, value, token=part.token, metadata=metadata), children


def declared_type(annotation: ASTNode | None, *, collections: bool = False) -> ASTNode | None:
    if annotation and (annotation.children or collections and annotation.token.type in COLLECTION_ANNOTATIONS):
        return type_tree(annotation)
    return None


def type_parameter_metadata(parts: list[ASTNode]) -> dict:
    bounds = [type_tree(part.children[0]) if part.children else None for part in parts]
    return {
        "type_parameters": tuple(part.value for part in parts),
        "type_parameter_bounds": tuple(
            bound.value if bound is not None and bound.type == ASTType.IDENTIFIER else bound for bound in bounds
        ),
    }


def unwrap_unsafe(nodes: list[ASTNode]) -> list[ASTNode]:
    if not any(node.type == ASTType.UNSAFE_BLOCK for node in nodes):
        return nodes
    result = []
    for node in nodes:
        if node.type == ASTType.UNSAFE_BLOCK:
            for statement in node.children:
                statement.metadata["unsafe"] = True
                result.append(statement)
        else:
            result.append(node)
    return result


def clear_shorthand(pattern: ASTNode) -> None:
    """A destructuring binding has no implicit match guard, even in a for loop."""
    pending = [pattern]
    while pending:
        part = pending.pop()
        part.metadata.pop("shorthand", None)
        pending.extend(part.children)


def adapt(node: ASTNode) -> ASTNode:
    kind = node.type
    if kind == "TypeAnnotation":
        if node.token.type == TokenLiteral.NONE:
            node.token = replace(node.token, type=TokenLiteral.NONE)
        elif node.value in ("STRING", "CHAR", "BYTE", "COMPLEX") or (
            node.value == "ELLIPSIS" and node.token.value == "Ellipsis"
        ):
            node.token = replace(node.token, type=TokenAnnotationTypes(node.value))
        return node
    if kind == "Block":
        node.children = unwrap_unsafe(node.children)
        return node
    if kind in (
        "BoundTypes",
        "TestGenerator",
        "GroupedReturnType",
        "TypeNamedArgument",
        "TypeRowField",
        "RowTail",
        "ArrayLength",
        "EmptyTypeArguments",
        "ContractMessage",
        "SourceStart",
        "SourceEnd",
        "Parameter",
        "Parameters",
        "ReturnType",
        "Condition",
        "ComparisonOperators",
        "ComparisonOperands",
        "ComparisonOperator",
        "ImportedName",
        "ModuleAlias",
        "TypeParameters",
        "TypeParameter",
        "TypeArguments",
        "SelfArguments",
        "VariantResult",
        "EnumVariant",
        "Parents",
        "Modifier",
        "Modifiers",
        "EmptyMember",
        "Unannotated",
        "EffectList",
        "HandlerBinding",
        "HandlerBindings",
        "OperationReference",
        "OperationName",
        "MatrixShape",
        "LiteralSuffix",
        "ForBindings",
        "ExternABI",
        "ExternName",
        "Variadic",
    ):
        return node
    if kind == "ImplicitFloat":
        return ASTNode(ASTType.FLOAT_LITERAL, node.value)
    if kind == "TemplateText":
        node.type = ASTType.STRING_LITERAL
        return node
    if kind == "AssertMatchesCall":
        value, pattern, start, stop, end = node.children
        node.type = ASTType.CALL_EXPRESSION
        node.children = [value]
        node.metadata.update(assert_pattern=pattern, _pattern_span=(start.token, stop.token), _source_end=end.token)
        return node
    if kind == "Parenthesized":
        inner = node.children[0]
        if inner.type == ASTType.CUSTOM_NUMERIC_LITERAL:
            inner.metadata["parenthesized"] = True
        return inner
    if kind == "IndexedCall":
        receiver = node.children.pop()
        return ASTNode(
            ASTType.CALL_EXPRESSION,
            "__junction_index_call",
            node.children,
            node.token,
            {"junction_callable_receiver_expression": receiver},
        )
    if kind == "ReceiverMember":
        receiver, selector = node.children
        name = f"__junction_receiver_{node.token.line}_{node.token.column}"
        return ASTNode(
            ASTType.CLASS_MEMBER_ACCESS, name, [selector], node.token, {"junction_receiver_expression": receiver}
        )
    if kind == "ShorthandPattern":
        node.type = ASTType.IDENTIFIER_PATTERN
        node.metadata["shorthand"] = True
        return node
    if kind == "BareStructPattern":
        node.type = ASTType.STRUCT_PATTERN
        node.metadata["without_fields"] = True
        return node
    if kind in ("FinishingMethod", "OwnedDeclaration"):
        declaration = node.children[0]
        if kind == "FinishingMethod":
            declaration.metadata["finishes"] = "self"
        else:
            declaration.metadata["ownership"] = node.value
        return declaration
    if kind == "ExternWrapper":
        *names, target = node.children
        target.metadata["extern_abi"] = names[0].value
        if len(names) > 1:
            target.metadata["c_name"] = names[1].value
        if target.type != ASTType.EXTERN_DECLARATION:
            target.metadata["c_export"] = True
        return target
    if kind in ("DerivedAttribute", "FinishesAttribute", "VerifyAttribute", "ReprAttribute"):
        decoration, root = node.children
        target = root
        while target.type == ASTType.EXPORT_DECLARATION or (
            kind == "DerivedAttribute" and target.type == ASTType.DECORATOR
        ):
            target = target.children[0]
        attribute = {
            "DerivedAttribute": ("derive", tuple(decoration.children)),
            "FinishesAttribute": ("finishes", decoration.children[0].value if decoration.children else None),
            "VerifyAttribute": ("verify_strict", True),
            "ReprAttribute": ("repr_c", True),
        }[kind]
        target.metadata[attribute[0]] = attribute[1]
        return root
    if kind == "TypeAliasDeclaration":
        node.type = getattr(ASTType, "TYPE_ALIAS_DECLARATION", kind)
        node.metadata["base"] = type_tree(node.children[0])
        node.children = []
        return node
    node.type = ASTType(kind)
    node.children = unwrap_unsafe(node.children)
    parts = node.children
    if kind == "ImportStatement":
        if parts and parts[0].type == "ModuleAlias":
            node.metadata["alias"] = parts[0].value
            node.children = []
        else:
            for item in parts:
                alias = item.children[0].value if item.children else item.value
                item.value = (item.value, alias)
                item.type = ASTType.IDENTIFIER
                item.children = []
    elif kind == "Decorator":
        decoration, target = parts
        node.value = decoration
        node.children = [target]
    elif kind == "ClassDeclaration" or kind == "ProtocolDeclaration" or kind == "EffectDeclaration":
        type_params, parents, *members = parts
        generics = type_parameter_metadata(type_params.children)
        bases = tuple(type_tree(parent) for parent in parents.children)
        node.children = [member for member in members if member.type != "EmptyMember"]
        if kind == "ClassDeclaration":
            is_abstract = parents.value == "abstract"
            node.metadata = {
                "bases": tuple(b.value for b in bases),
                "base_type_arguments": bases,
                "is_abstract": is_abstract,
                **generics,
            }
            if is_abstract:
                for member in node.children:
                    if member.type == ASTType.CLASS_METHOD:
                        member.value.is_abstract = member.value.is_abstract_stub
        elif kind == "ProtocolDeclaration":
            node.value = ASTProtocolDeclaration(node.value, parents=bases, **generics)
            node.metadata["type_parameter_bounds"] = generics["type_parameter_bounds"]
    elif kind in ("ClassMethod", "ProtocolMethod", "EffectOperation"):
        modifiers, fn = parts
        flags = {flag.value for flag in modifiers.children}
        node.children = fn.children
        if kind == "ClassMethod":
            node.value = ASTClassMethod(fn.value, "STATIC" in flags, "PUB" in flags, "OVERRIDE" in flags)
            node.metadata = fn.metadata
            if len(fn.children) == 1:
                statement = fn.children[0]
                node.value.is_abstract_stub = (
                    statement.type == ASTType.IDENTIFIER
                    and statement.value == "pass"
                    or statement.type == ASTType.ELLIPSIS_LITERAL
                    or statement.type == ASTType.RETURN_STATEMENT
                    and not statement.children
                )
        elif kind == "ProtocolMethod":
            if fn.value.return_type_node is not None and fn.value.return_type in COLLECTION_ANNOTATIONS:
                fn.value.return_type = TokenAnnotationTypes.OBJECT
                fn.value.return_type_name = str(fn.value.return_type_node.value)
            node.value = ASTProtocolMethod(fn.value, "STATIC" in flags)
        else:
            written = fn.value.return_type_token
            if written is not None and fn.value.return_type_node is None:
                value = written.value if written.type == "IDENTIFIER" else written.type
                fn.value.return_type_node = ASTNode(ASTType.IDENTIFIER, value, token=written)
            fn.value.return_type = fn.value.return_type_node.value
            fn.value.return_type_name = None
            fn.value.return_type_token = None
            node.value = fn.value
    elif kind == "ProtocolAssociatedType":
        node.value = ASTProtocolAssociatedType(node.value)
    elif kind in ("VariableDeclaration", "ConstantDeclaration", "RecordField", "ClassAttribute", "ProtocolField"):
        flags = {flag.value for flag in parts.pop().children} if parts and parts[-1].type == "Modifiers" else set()
        annotation = parts.pop(0) if parts and parts[0].type == "TypeAnnotation" else None
        value_kind, type_name = annotation_kind(annotation)
        declared = declared_type(annotation, collections=kind in ("VariableDeclaration", "ConstantDeclaration"))
        annotation_token = annotation.token if annotation and declared is None else None
        if (
            declared is not None
            and declared.type == ASTType.JUNCTION_TYPE
            and kind in ("VariableDeclaration", "ConstantDeclaration")
        ):
            type_name = declared.value
        if kind in ("RecordField", "ClassAttribute", "ProtocolField"):
            if declared is not None:
                value_kind, type_name = TokenAnnotationTypes.OBJECT, str(declared.value)
            if annotation and annotation.token.type == "NONE":
                declared, annotation_token = type_tree(annotation), None
            if kind == "RecordField":
                node.value = ASTRecordField(
                    node.value, value_kind, type_name, declared, parts[0] if parts else None, annotation_token
                )
            elif kind == "ProtocolField":
                node.value = ASTProtocolField(node.value, value_kind, type_name, declared, annotation_token)
            else:
                node.value = ASTClassAttribute(
                    node.value,
                    value_kind,
                    "STATIC" in flags,
                    "PUB" in flags,
                    "CONST" in flags,
                    type_name,
                    declared,
                    annotation_token,
                )
                if not parts:
                    parts.append(ASTNode(ASTType.NONE_LITERAL))
        else:
            if annotation and annotation.token.type == "NONE":
                declared, annotation_token = type_tree(annotation), None
            if not parts:
                parts.append(
                    TYPE_DEFAULT_FACTORIES.get(value_kind, TYPE_DEFAULT_FACTORIES[TokenAnnotationTypes.NONE])()
                )
            elif annotation is None:
                initializer = parts[0]
                value_kind = TYPE_PARSE.get(cast(ASTType, initializer.type), TokenAnnotationTypes.NONE)
                if initializer.type == ASTType.INTEGER_LITERAL:
                    try:
                        fits_default = decode_integer_literal(initializer.value) < 2**31
                    except ValueError:
                        # Keep the spelling for the analyzer's range diagnostic even
                        # when the host rejects conversion of a long decimal string.
                        fits_default = False
                    if not fits_default:
                        value_kind = TokenAnnotationTypes.NONE
            node.value = ASTDeclaration(node.value, value_kind, type_name, declared, annotation_token)
    elif kind in ("RecordDeclaration", "EnumDeclaration"):
        node.metadata = type_parameter_metadata(parts.pop(0).children)
        if kind == "EnumDeclaration":
            for variant in parts:
                variant.type = ASTType.RECORD_DECLARATION
                result = None
                if variant.children and variant.children[-1].type == "VariantResult":
                    result = type_tree(variant.children.pop().children[0])
                variant.metadata = {**node.metadata, "enum": node.value, "result_type": result}
    elif kind in ("CallExpression", "RecordLiteral", "Identifier", "ClassMemberAccess"):
        if parts and parts[-1].type == "SourceEnd":
            node.metadata["_source_end"] = parts.pop().token
        if kind == "ClassMemberAccess" and node.token.value in ("string", "char", "byte", "complex"):
            node.token = replace(node.token, type=TokenAnnotationTypes(node.token.type))
        if parts and parts[-1].type == "TypeArguments":
            node.metadata["type_arguments"] = tuple(type_tree(a) for a in parts.pop().children)
        if parts and parts[-1].type == "SelfArguments":
            node.metadata["type_arguments"] = [
                ASTNode(ASTType.IDENTIFIER, part.value, token=part.token) for part in parts.pop().children
            ]
    elif kind == "ContractClause":
        content, end, *extra = parts
        node.children = [content]
        node.metadata["_source_end"] = end.token
        for item in extra:
            if item.type == "ContractMessage":
                node.metadata["message"] = item.value
            else:
                node.metadata["_source_start"] = item.token
    elif kind == "RefinementDeclaration":
        base, where = parts
        node.metadata["base"] = type_tree(base)
        node.metadata["where"] = where
        node.children = []
    elif kind in ("FunctionDeclaration", "MainDeclaration", "LambdaExpression", "ExternDeclaration"):
        params: list[ASTTypeValue] = []
        result_type = None if kind == "LambdaExpression" else TokenAnnotationTypes.NONE
        result_name = result_token = result_type_node = None
        flavor = []
        effects: tuple[str, ...] = ()
        pure = False
        generics = type_parameter_metadata([])
        if parts and parts[0].type == "Parameters":
            parameters, returns, block, type_params, effect_list = parts
            generics = type_parameter_metadata(type_params.children)
            flavor = parameters.value.split("+")
            effects = tuple(str(type_tree(effect).value) for effect in effect_list.children)
            pure = "pure" in flavor or (effect_list.value == "explicit" and not effects)
            for param in parameters.children:
                if param.type == "Variadic":
                    node.metadata["extern_variadic"] = True
                    continue
                annotation = param.children[0] if param.children[0].type != "Unannotated" else None
                declared = declared_type(annotation)
                p_kind, p_name = annotation_kind(annotation)
                if declared is not None and declared.type == ASTType.JUNCTION_TYPE:
                    p_name = str(declared.value)
                params.append(
                    ASTTypeValue(
                        param.value,
                        p_kind,
                        p_name,
                        declared,
                        default=param.children[1] if len(param.children) > 1 else None,
                        has_annotation=annotation is not None,
                        type_token=annotation.token if annotation is not None and declared is None else None,
                    )
                )
            if returns.children:
                ret = returns.children[0]
                if ret.type == "GroupedReturnType":
                    result_type = TokenAnnotationTypes.OBJECT
                    result_type_node = type_tree(ret.children[0])
                    result_name = str(result_type_node.value)
                else:
                    result_type, result_name = annotation_kind(ret)
                    result_type_node = declared_type(ret, collections=kind != "LambdaExpression")
                    result_token = ret.token if result_type_node is None else None
                    if kind == "LambdaExpression" and result_type_node is not None:
                        result_type, result_name = None, None
            node.children = block.children
        node.value = ASTFunctionDeclaration(
            node.value,
            params,
            result_type,
            return_type_name=result_name,
            return_type_node=result_type_node,
            return_type_token=result_token,
            is_async="async" in flavor,
            is_pure=pure,
            is_lemma="lemma" in flavor,
            effects=effects,
            **generics,
        )
    elif kind == "TestDeclaration":
        routine, *generators = parts
        exposed = {param.name: param for param in routine.value.params}
        node.children = [
            routine,
            *(
                generator_function(routine.value.name, exposed[entry.value], entry.children[0], node.token)
                for entry in generators
            ),
        ]
    elif kind == "MatrixLiteral":
        node.value = tuple(map(int, parts.pop().value.split(",")))
    elif kind == "CustomNumericLiteral":
        literal, suffix = split_custom_numeric_literal(node.value)
        number_type = ASTType.FLOAT_LITERAL if match_float_literal(literal) is not None else ASTType.INTEGER_LITERAL
        node.value = suffix
        node.children = [ASTNode(number_type, literal, token=node.token)]
    elif kind == "LiteralDeclaration":
        type_node, expression, suffix_node = parts
        node.children = [type_tree(type_node), expression]
        node.metadata["suffix_token"] = suffix_node.token
    elif kind == "PerformExpression":
        operation = parts.pop()
        node.value = (operation.value, operation.children[0].value)
    elif kind == "HandlerClause":
        bindings = parts.pop()
        operation = parts.pop()
        node.value = (operation.value, operation.children[0].value, tuple(arg.value for arg in bindings.children))
        node.metadata["short_form"] = bindings.value == "short"
    elif kind == "TryStatement":
        node.value = parts.pop(0).children
    elif kind == "CatchClause":
        *patterns, block = parts
        node.value = patterns[0] if patterns else None
        node.children = block.children
        node.token = None
    elif kind == "FinallyClause":
        node.value = None
        node.token = None
    elif kind in ("MatchExpression", "MatchStatement"):
        node.value = parts.pop(0)
    elif kind == "TypeTest":
        node.metadata["test_type"] = type_tree(parts.pop())
    elif kind == "TypePattern":
        node.metadata["pattern_type"] = type_tree(parts.pop())
        node.value = None
    elif kind == "RestPattern" and parts:
        node.metadata["record_rest_type"] = type_tree(parts.pop())
    elif kind == "RangePattern":
        node.value = TOKEN_KINDS[node.value]
    elif kind == "MapEntry":
        node.value = node.value or None
    elif kind in ("IfStatement", "ElseIfStatement"):
        node.value, block = parts
        node.children = block.children
    elif kind == "LoopStatement":
        condition, block = parts
        node.value = condition.children[0] if condition.children else None
        node.children = block.children
    elif kind == "ForStatement":
        bindings, iterable, block = parts
        targets = []
        destructuring = []
        for pattern in bindings.children:
            if pattern.type in (ASTType.IDENTIFIER_PATTERN, ASTType.WILDCARD_PATTERN):
                text = pattern.value if pattern.type == ASTType.IDENTIFIER_PATTERN else "_"
                pattern.type, pattern.value = ASTType.IDENTIFIER, text
                targets.append(pattern)
                continue
            else:
                clear_shorthand(pattern)
                text = f".for.{pattern.token.line}.{pattern.token.column}"
                value = ASTNode(ASTType.IDENTIFIER, text, token=pattern.token)
                destructuring.append(
                    ASTNode(ASTType.DESTRUCTURING_DECLARATION, children=[value, pattern], token=pattern.token)
                )
            targets.append(ASTNode(ASTType.IDENTIFIER, text, token=pattern.token))
        node.value = targets
        node.children = [*targets, iterable, *destructuring, *block.children]
    elif kind == "DestructuringDeclaration":
        if node.value == "const":
            node.metadata["is_const"] = True
        node.value = None
    elif kind in (
        "ConditionalStatement",
        "ElseStatement",
        "AssignmentExpression",
        "BreakStatement",
        "ContinueStatement",
        "ListLiteral",
        "TupleLiteral",
        "SetLiteral",
        "MapLiteral",
        "IndexExpression",
        "StringTemplate",
        "TernaryExpression",
        "CoalesceExpression",
        "SafeMemberExpression",
        "TryExpression",
        "AwaitExpression",
        "MatchArm",
        "ListPattern",
        "TuplePattern",
        "OrPattern",
        "WildcardPattern",
        "PipeExpression",
        "HandleExpression",
        "ResumeExpression",
        "AbortExpression",
        "UnsafeBlock",
        "DestructuringAssignment",
        "ArrayLiteral",
        "ComptimeExpression",
    ):
        node.value = None
    elif kind == "ChainedComparisonExpression":
        operators, operands = parts
        node.value = tuple(TOKEN_KINDS[op.value] for op in operators.children)
        node.metadata["operator_tokens"] = tuple(op.token for op in operators.children)
        node.children = operands.children
    elif kind == "ReturnStatement" and parts and parts[0].type == ASTType.ABORT_EXPRESSION:
        return parts[0]
    elif kind == "AssertStatement":
        node.value = node.token.type
        node.metadata["_source_end"] = parts.pop().token
    elif kind in ("ReturnStatement", "JunctionLiteral"):
        node.value = node.token.type
    elif kind in ("YieldStatement", "YieldFromStatement", "SpreadExpression"):
        node.value = None
    elif kind in ("UnaryExpression", "BinaryExpression", "LogicalExpression", "RangeExpression"):
        node.value = TOKEN_KINDS.get(node.value, node.value)
        if (
            kind == "UnaryExpression"
            and node.value == "-"
            and len(parts) == 1
            and parts[0].type == ASTType.CUSTOM_NUMERIC_LITERAL
            and not parts[0].metadata.get("parenthesized")
        ):
            node.metadata["negate_custom_payload"] = True
    elif kind == "CastExpression":
        node.value = TokenAnnotationTypes(node.value)
        node.token = replace(node.token, type=node.value)
    elif kind == "NoneLiteral":
        node.value = None
    if kind in ("DestructuringDeclaration", "DestructuringAssignment"):
        clear_shorthand(node.children[1])
    if kind in {"FunctionDeclaration", "MainDeclaration", "LoopStatement", "ForStatement", "RecordDeclaration"}:
        clauses = [child for child in node.children if child.type == ASTType.CONTRACT_CLAUSE]
        if clauses:
            node.metadata["contract"] = tuple(clauses)
            node.children = [child for child in node.children if child.type != ASTType.CONTRACT_CLAUSE]
    return node
