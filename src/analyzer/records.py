"""Semantic analysis for immutable record declarations and literals."""

from __future__ import annotations

from graphlib import CycleError, TopologicalSorter
from typing import Any

from src.analyzer.core_protocols import PIPELINE_ERROR
from src.analyzer.renamed_names import old_code_help
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import RecordSymbol, VariableSymbol, persistent_arguments
from src.analyzer.open_types import is_open, open_parameters
from src.analyzer.place_help import place_help
from src.analyzer.type_parts import too_deep_to_specialize
from src.analyzer.types import (
    CALLABLE,
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    MapType,
    MatrixType,
    OptionType,
    ProtocolType,
    RecordType,
    RangeType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
    is_json,
)
from src.analyzer.tasks import _mentions_type_parameter
from src.lexer.token import TokenAnnotationTypes
from src.parser.generics import type_place
from src.parser.schema import ASTNode, ASTType


_LAYOUTS = {ASTType.RECORD_DECLARATION, ASTType.ENUM_DECLARATION}
# The expressions that make a value whose type arguments its own parts decide.
BUILDERS = {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS, ASTType.RECORD_LITERAL}


def _named_records(node: ASTNode, records: dict[str, ASTNode]) -> list[str]:
    """Names of ``records`` that appear anywhere in ``node``, including type annotations."""
    found: list[str] = []
    pending: list[object] = [node]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            if item in records and item not in found:
                found.append(item)
        elif isinstance(item, ASTNode):
            pending.append(item.value)
            pending.extend(item.children)
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
        elif isinstance(item, SemanticType) and item.wide is not None:
            pending.append(item.wide)  # A refined type leads to its declaration, and that leads back to the type.
        elif hasattr(item, "__dataclass_fields__"):
            pending.extend(getattr(item, name) for name in item.__dataclass_fields__)
    return found


def _record_literals(node: ASTNode) -> list[ASTNode]:
    """The record literals anywhere in an expression, blocks and match arms included."""
    found = []
    pending: list[object] = [node]
    while pending:
        item = pending.pop()
        if isinstance(item, ASTNode):
            if item.type == ASTType.RECORD_LITERAL:
                found.append(item)
            pending.extend((item.value, *item.children, item.metadata.get("junction_receiver_expression")))
    return found


def record_dependency_order(body: list[ASTNode]) -> list[ASTNode]:
    """Return ``body`` in source order, except that a record declaration moves before the first node naming it.

    Record fields are resolved when their declaration is visited, so a record used before its declaration
    (in a value, a function, or another record's field default) must be visited first. Records that are only
    used after their declaration keep their position, so their defaults can still read earlier values.
    """
    records = {str(node.value): node for node in body if node.type in _LAYOUTS}
    if not records:
        return list(body)
    last = max(index for index, node in enumerate(body) if node.type in _LAYOUTS)
    ordered: list[ASTNode] = []
    placed: set[int] = set()
    # An enum and its variants keep together: the enum comes last, when the types of all its fields are known.
    groups = {
        variant: [*(records[name] for name in node.metadata["variants"]), node]
        for node in records.values()
        if node.type == ASTType.ENUM_DECLARATION
        for variant in (*node.metadata["variants"], node.value)
    }

    def place(node: ASTNode) -> None:
        if id(node) in placed:
            return
        group = groups.get(str(node.value), [node]) if node.type in _LAYOUTS else [node]
        placed.update(map(id, group))
        for member in group:
            for name in _named_records(member, records):
                place(records[name])
        ordered.extend(group)

    for node in body[:last]:
        place(node)
    ordered.extend(node for node in body[last:] if id(node) not in placed)
    return ordered


class RecordAnalyzerMixin:
    def _record_union_supported(self, semantic_type: UnionType) -> bool:
        return all(
            member in {BOOL, BYTE, CHAR, COMPLEX, FLOAT32, FLOAT64, INT8, INT32, INT64, STRING}
            or isinstance(member, TypeParameterType)
            or isinstance(member, (MapType, MatrixType))
            or isinstance(member, CollectionType)
            and member.name.startswith(("list[", "set["))
            or isinstance(member, (EnumType, OptionType, RecordType, TupleType))
            or isinstance(member, GenericType)
            and isinstance(member.base, RecordType)
            or persistent_arguments(member) is not None
            for member in semantic_type.members
        )

    def _validate_record_application_type(
        self, semantic_type: SemanticType, node: ASTNode, checked: set[SemanticType] | None = None
    ) -> None:
        checked = set() if checked is None else checked
        if isinstance(semantic_type, UnionType) and not self._record_union_supported(semantic_type):
            self._raise_error("Record field cannot store unsupported value ABI", node, TypeMismatchError, code="E0381")
        if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType):
            # `_validate_record_cycles` reports a cycle, and a record that grows without an end.
            if semantic_type in checked or too_deep_to_specialize(semantic_type):
                return
            checked.add(semantic_type)
            symbol = self._type_symbol(semantic_type.base)  # type: ignore[attr-defined]
            if isinstance(symbol, RecordSymbol):
                substitutions = dict(zip(symbol.type_parameters, semantic_type.arguments, strict=True))
                for field in symbol.fields.values():
                    self._validate_record_application_type(
                        self._substitute_type(field.type, substitutions), node, checked
                    )
            return
        nested: tuple[SemanticType, ...] = ()
        if isinstance(semantic_type, (ArrayType, CollectionType, OptionType, RangeType)):
            nested = (semantic_type.element if hasattr(semantic_type, "element") else semantic_type.inner,)
        elif isinstance(semantic_type, MapType):
            nested = (semantic_type.key, semantic_type.value)
        elif isinstance(semantic_type, ResultType):
            nested = (semantic_type.success, semantic_type.error)
        elif isinstance(semantic_type, TupleType):
            nested = semantic_type.elements
        else:
            nested = persistent_arguments(semantic_type) or ()
        for child in nested:
            self._validate_record_application_type(child, node, checked)

    def _validate_default_cycles(self: Any) -> None:
        """Reject a field default that needs its own value, as `N { next: T = T.N {} }` does."""
        owners = [
            (symbol, field)
            for node in self._ast.get("body", [])
            if node.type == ASTType.RECORD_DECLARATION
            and isinstance(symbol := self.current_scope.lookup(node.value), RecordSymbol)
            for field in node.children
            if field.type == ASTType.RECORD_FIELD and field.children
        ]
        fields = {f"{symbol.codegen_name}.{field.value.name}": (symbol, field) for symbol, field in owners}
        needs = {
            key: [name for literal in _record_literals(field.children[0]) for name in self._defaults_of(literal)]
            for key, (_, field) in fields.items()
        }
        try:
            TopologicalSorter(needs).prepare()
        except CycleError as error:
            symbol, field = fields[error.args[1][0]]
            name = field.value.name
            self._raise_error(
                f"The default of field '{name}' of '{symbol.name}' needs itself",
                field,
                code="E0379",
                note="A record or variant built without the field evaluates its default again, without an end",
                help=f"Use a default that does not build '{symbol.name}', or remove it",
            )

    def _defaults_of(self: Any, literal: ASTNode) -> list[str]:
        """The fields whose defaults a record literal evaluates."""
        kind = self._node_type(literal)
        if isinstance(kind, EnumType):
            record = kind.symbol.variants[str(literal.value).rpartition(".")[2]]
        else:
            record = self.current_scope.lookup(str(literal.value))
        if not isinstance(record, RecordSymbol) or any(
            field.type == ASTType.SPREAD_EXPRESSION for field in literal.children
        ):
            return []
        supplied = {str(field.value) for field in literal.children}
        return [f"{record.codegen_name}.{name}" for name in record.fields if name not in supplied]

    def _visit_RecordDeclaration(self, node: ASTNode) -> None:
        record = self.current_scope.lookup(node.value)
        if not isinstance(record, RecordSymbol):
            self._raise_error(f"Record '{node.value}' already declared", node, code="E0360")
        self._push_type_parameters(record.type_parameters, record.type_parameter_bounds)
        try:
            for member in node.children:
                declaration = member.value
                if (
                    declaration.declared_type is None
                    and declaration.type_name is None
                    and declaration.attr_type == TokenAnnotationTypes.NONE
                    and not member.children
                ):
                    self._raise_error(  # type: ignore[attr-defined]
                        f"{record.noun} field '{declaration.name}' requires a type or default value",
                        member,
                        TypeMismatchError,
                        code="E0373",
                    )
                field_type = self._field_type(member)
                if declaration.name in record.fields:
                    self._raise_error(
                        f"Duplicate {record.noun.lower()} field '{declaration.name}'", member, code="E0360"
                    )
                default = member.children[0] if member.children else None
                initializer_effects = frozenset()
                if default is not None:
                    previous_expected = self._expected_expression_type
                    self._expected_expression_type = field_type
                    self._declare_wide_literal(default, field_type)
                    try:
                        value, initializer_effects = self._capture_initializer_effects(default, field_type)
                    finally:
                        self._expected_expression_type = previous_expected
                    self._contextualize_literal(value, field_type)  # type: ignore[attr-defined]
                    if self._contains_type_parameter(field_type):
                        self._raise_error(
                            f"Generic {record.noun.lower()} field default for '{declaration.name}' cannot depend on a type parameter",
                            member,
                            TypeMismatchError,
                            code="E0372",
                        )
                    if (
                        declaration.declared_type is None
                        and declaration.type_name is None
                        and declaration.attr_type == TokenAnnotationTypes.NONE
                    ):
                        field_type = self._value_type(value)  # type: ignore[attr-defined]
                    value_type = self._placed_type(value, field_type)  # type: ignore[attr-defined]
                    if not isinstance(field_type, TypeParameterType) and not self._is_assignable(
                        field_type, value_type, member
                    ):
                        self._raise_error(
                            f"Cannot assign {self._node_type(value)} to {field_type}",
                            member,
                            TypeMismatchError,
                            code="E0303",
                            note=f"{record.noun} field '{declaration.name}' is declared as {field_type}",
                            help=place_help(value, value_type, field_type, f"Provide a value of type {field_type}"),
                        )
                    self._convert_storage(value, field_type)
                record.fields[declaration.name] = VariableSymbol(
                    declaration.name,
                    field_type,
                    value=default.value if default is not None else None,
                    is_mutable=False,
                    is_const=True,
                    is_initialized=default is not None,
                    initializer_effects=initializer_effects,
                )
                self._validate_record_storage(field_type, member, record.noun)
        finally:
            self._pop_type_parameters()
        self._close_json_fields(record)  # type: ignore[attr-defined]
        self._record_type(node, record.type)

    def _validate_record_storage(self, semantic_type: SemanticType, node: ASTNode, noun: str = "Record") -> None:
        if is_json(semantic_type):
            return
        if isinstance(semantic_type, UnionType) and not self._record_union_supported(semantic_type):
            self._raise_error(f"{noun} field cannot store unsupported value ABI", node, TypeMismatchError, code="E0381")
        held = persistent_arguments(semantic_type)
        base = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
        if held is None and (isinstance(base, (ClassType, ProtocolType, FunctionType)) or base == CALLABLE):
            self._raise_error(f"{noun} field cannot store '{semantic_type}'", node, TypeMismatchError, code="E0381")
        nested = held or ()
        if isinstance(semantic_type, (ArrayType, CollectionType, OptionType, RangeType)):
            nested = (semantic_type.element if hasattr(semantic_type, "element") else semantic_type.inner,)
        elif isinstance(semantic_type, MapType):
            nested = (semantic_type.key, semantic_type.value)
        elif isinstance(semantic_type, ResultType):
            nested = (semantic_type.success, semantic_type.error)
        elif isinstance(semantic_type, TupleType):
            nested = semantic_type.elements
        elif isinstance(semantic_type, UnionType):
            nested = semantic_type.members
        elif isinstance(semantic_type, EnumType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            nested = semantic_type.arguments
        for child in nested:
            self._validate_record_storage(child, node, noun)

    def _record_field(self: Any, record: RecordSymbol, name: str) -> Any:
        """Find a field, also one of a declaration whose defaults are still being analyzed, or return None."""
        if name in record.fields or not isinstance(record.declaration, ASTNode):
            return record.fields.get(name)
        member = next(
            (
                field
                for field in record.declaration.children
                if field.type == ASTType.RECORD_FIELD and field.value.name == name
            ),
            None,
        )
        if member is None:
            return None
        declaration = member.value
        if declaration.declared_type is None and declaration.type_name is None:
            if declaration.attr_type == TokenAnnotationTypes.NONE:
                self._raise_error(
                    f"The type of field '{name}' of '{record.name}' is not known yet",
                    member,
                    TypeMismatchError,
                    code="E0373",
                    help=f"Write the type of '{name}'",
                )
        self._push_type_parameters(record.type_parameters, record.type_parameter_bounds)
        try:
            return VariableSymbol(name, self._field_type(member), is_const=True)
        finally:
            self._pop_type_parameters()

    def _field_type(self: Any, member: ASTNode) -> SemanticType:
        declaration = member.value
        if declaration.declared_type is not None:
            return self._type_from_ast(declaration.declared_type)
        if declaration.type_name:
            return self._validate_named_type(declaration.type_name, type_place(declaration, member))
        return self._annotation_type(declaration.attr_type, declaration.type_name, type_place(declaration, member))

    def _visit_RecordLiteral(self, node: ASTNode) -> ASTNode:
        record = self.current_scope.lookup(str(node.value))
        if not isinstance(record, RecordSymbol):
            self._reject_handle_type_value(record, node)  # type: ignore[attr-defined]
            self._reject_record_literal_name(record, node)  # type: ignore[attr-defined]
            self._raise_error(f"Unknown record '{node.value}'", node, code="E0361")
        if "contract_checked" in node.metadata and id(node) in self.node_types:  # type: ignore[attr-defined]
            return node  # The call of its check visits it again, as an argument.
        if record.type == PIPELINE_ERROR and not self.module_name.startswith("std."):  # type: ignore[attr-defined]
            self._raise_error(  # type: ignore[attr-defined]
                "A program cannot build a PipelineError",
                node,
                code="E0300",
                help="Declare a record with a `message`, and return it as an Error",
            )
        enum = record.enum
        if enum:
            self._check_variant_literal(record, node)  # type: ignore[attr-defined]
        elif "." in str(node.value):
            self._raise_error(
                f"'{node.value}' is not a plain name",
                node,
                code="E0438",
                help=f"A record literal takes a plain name: import '{record.name}' by name to build it",
            )
        explicit_nodes = node.metadata.get("type_arguments", ())
        if explicit_nodes and len(explicit_nodes) != len(record.type_parameters):
            self._raise_error(
                f"{record.noun} '{node.value}' expects {len(record.type_parameters)} type argument(s), got {len(explicit_nodes)}",
                node,
                code="E0372",
            )
        bindings = (
            {
                name: self._type_from_ast(type_node)
                for name, type_node in zip(record.type_parameters, explicit_nodes, strict=True)
            }
            if explicit_nodes
            else {}
        )
        if enum:
            self._solve_written_arguments(record, bindings, node)  # type: ignore[attr-defined]
        # Explicit type arguments win: field values only infer the remaining parameters.
        fixed = dict(bindings)
        expected = self._expected_expression_type
        hints: dict[str, SemanticType] = {}
        if not explicit_nodes and enum:
            hints = self._expected_variant_arguments(expected, record, node)  # type: ignore[attr-defined]
        elif not explicit_nodes and isinstance(expected, GenericType) and expected.base == record.type:
            hints = dict(zip(record.type_parameters, expected.arguments, strict=True))
        hints = {name: argument for name, argument in hints.items() if not is_open(argument)}
        bindings.update(hints)
        # A concrete expected argument wins too; one that names a type parameter is only a hint.
        fixed.update({name: hint for name, hint in hints.items() if not _mentions_type_parameter(hint)})
        seen: set[str] = set()
        has_spread = any(field.type == ASTType.SPREAD_EXPRESSION for field in node.children)
        supplied = {str(field.value): field for field in node.children if field.type != ASTType.SPREAD_EXPRESSION}
        if isinstance(record.declaration, ASTNode) and not has_spread:
            # The default of a field can build a record whose declaration is not analyzed to its end.
            for field in record.declaration.children:
                if field.type == ASTType.RECORD_FIELD and field.value.name not in {*supplied, *record.fields}:
                    if field.children:
                        self._check_effects(self._pending_initializer_effects(field.children[0]), node)
                    else:
                        self._raise_error(
                            f"Missing required field '{field.value.name}'",
                            node,
                            code="E0302",
                            note=f"{record.noun} '{record.name}' declares '{field.value.name}' without a default",
                            help=f"Provide a value for '{field.value.name}'",
                        )
        # A number literal takes the type that the other fields decide, so it comes after them.
        for field_node in sorted(node.children, key=lambda field: self._literal_rank(field.children[0])):  # type: ignore[attr-defined]
            if field_node.type == ASTType.SPREAD_EXPRESSION:
                source = self._node_type(self._safe_visit(field_node.children[0]))  # type: ignore[attr-defined]
                base = source.base if isinstance(source, GenericType) else source
                self._require_known(source)  # type: ignore[attr-defined]
                if base != record.type:
                    self._raise_error(  # type: ignore[attr-defined]
                        "Record spread requires the same nominal record type",
                        field_node,
                        TypeMismatchError,
                        code="E0300",
                    )
                if isinstance(source, GenericType):
                    for name, actual in zip(record.type_parameters, source.arguments, strict=True):
                        previous = bindings.get(name)
                        if previous is not None and previous != actual:
                            self._raise_error(  # type: ignore[attr-defined]
                                "Record spread requires the same specialized type",
                                field_node,
                                TypeMismatchError,
                                code="E0300",
                            )
                        bindings[name] = actual
                self._record_type(field_node, source)  # type: ignore[attr-defined]
                continue
            name = str(field_node.value)
            if name in seen and not has_spread:
                self._raise_error(f"Duplicate field '{name}'", field_node, code="E0360")
            seen.add(name)
            field = self._record_field(record, name)
            if field is None:
                self._raise_error(
                    f"Unknown field '{name}'",
                    field_node,
                    code="E0308",
                    note=f"{record.noun} '{record.name}' does not declare a field named '{name}'",
                    help=old_code_help(record, field_node) or f"Use one of the {record.noun.lower()}'s declared fields",
                )
            unbound = [name for name in record.type_parameters if name not in bindings]
            kind = self._expected_literal(  # type: ignore[attr-defined]
                field_node.children[0], self._substitute_type(field.type, bindings), unbound
            )
            if field_node.children[0].type in BUILDERS:
                # The arguments of `Weak(node)` decide its type, and the type of the field follows from it.
                kind = open_parameters(kind, unbound)
            value = self._visit_expecting(field_node.children[0], kind)
            if len(fixed) < len(record.type_parameters):
                if self._literal_rank(value) and not self._contains_type_parameter(kind):  # type: ignore[attr-defined]
                    self._enter_number_literal(value, kind.wide or kind)  # type: ignore[attr-defined]
                # What is left in a fixed type belongs to the enclosing body
                self._infer_type_arguments(
                    self._substitute_type(field.type, fixed),  # type: ignore[attr-defined]
                    self._node_type(value),
                    bindings,
                    field_node,
                )
            self._validate_record_storage(self._substitute_type(field.type, bindings), field_node)
        for name, field in record.fields.items():
            if name not in supplied and not has_spread:
                self._check_effects(field.initializer_effects, node)
            if name not in supplied and not has_spread and not field.is_initialized:
                self._raise_error(
                    f"Missing required field '{name}'",
                    node,
                    code="E0302",
                    note=f"{record.noun} '{record.name}' declares '{name}' without a default",
                    help=f"Provide a value for '{name}'",
                )
        self._infer_from_present_values(  # type: ignore[attr-defined]
            [
                (self._record_field(record, str(field.value)).type, self._node_type(field.children[0]))  # type: ignore[attr-defined]
                for field in node.children
                if field.type != ASTType.SPREAD_EXPRESSION
            ],
            record.type_parameters,
            bindings,
            node,
        )
        if enum:
            self._open_variant_parameters(record, bindings, node)  # type: ignore[attr-defined]
        for name in record.type_parameters:
            if name not in bindings or isinstance(bindings[name], UnknownType) and not is_open(bindings[name]):
                self._require_known_parts(node)  # type: ignore[attr-defined]
                self._raise_error(f"Could not infer type parameter '{name}'", node, code="E0373")
        self._type_record_literal(node, record, bindings)
        return node

    def _type_record_literal(self, node: ASTNode, record: RecordSymbol, bindings: dict[str, SemanticType]) -> None:
        """Convert the fields of a record literal to the type that ``bindings`` give it.

        An empty literal in a field can leave that type open. The fields then wait for the values beside the record.
        """
        if any(is_open(bindings[name]) for name in record.type_parameters):
            node.metadata["open_record"] = record
            self._record_type(node, record.applied(bindings))  # type: ignore[attr-defined]
            return
        self._validate_type_parameter_bounds(record, bindings, node)
        result = record.applied(bindings)
        for field_node in node.children:
            if field_node.type == ASTType.SPREAD_EXPRESSION:
                if self._node_type(field_node) != result:  # type: ignore[attr-defined]
                    self._raise_error(  # type: ignore[attr-defined]
                        "Record spread requires the same specialized type", field_node, TypeMismatchError, code="E0300"
                    )
                continue
            field = self._record_field(record, str(field_node.value))
            expected = self._substitute_type(field.type, bindings)
            if self._contains_type_parameter(expected):  # type: ignore[attr-defined]
                field_node.metadata["deferred_field_type"] = expected
            self._close_literal(field_node.children[0], expected)  # type: ignore[attr-defined]
            self._contextualize_literal(field_node.children[0], expected)  # type: ignore[attr-defined]
            actual = self._placed_type(field_node.children[0], expected)  # type: ignore[attr-defined]
            if not self._is_assignable(expected, actual, field_node):
                self._raise_error(
                    f"Cannot assign {actual} to {expected}",
                    field_node,
                    TypeMismatchError,
                    code="E0303",
                    note=f"{record.noun} field '{field.name}' is declared as {expected}",
                    help=place_help(field_node.children[0], actual, expected, f"Pass a value of type {expected}"),
                )
            self._convert_storage(field_node.children[0], expected)
        if not record.enum:  # the type of an enum has them
            node.metadata["resolved_type_arguments"] = tuple(bindings[name] for name in record.type_parameters)
        self._record_type(node, result)
        self._check_new_record(record, node, result)  # type: ignore[attr-defined]
