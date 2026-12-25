"""Row types: anonymous field-only protocols that only records satisfy."""

from __future__ import annotations

from typing import Any

from src.analyzer.schema import SemanticError
from src.analyzer.symbols import ProtocolSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import (
    ClassType,
    GenericType,
    ProtocolType,
    RecordType,
    SemanticType,
    UnionType,
)
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType

# `R: row` declares a row tail parameter; `row` is a kind only in a bound.
ROW_KIND = "row"
_FIELD_OWNERS: dict[str, str] = {
    ASTType.RECORD_DECLARATION: "record",
    ASTType.CLASS_DECLARATION: "class",
    ASTType.PROTOCOL_DECLARATION: "protocol",
}


def is_row_type(semantic_type: object) -> bool:
    """Rows are named by their canonical text, which no declared protocol name can start with."""
    return isinstance(semantic_type, ProtocolType) and semantic_type.name.startswith("{")


def _is_closed_row(row: ProtocolType) -> bool:
    return not row.name.endswith(", ...}")


def _row_nodes(node: ASTNode | None) -> list[ASTNode]:
    if node is None:
        return []
    found = [node] if node.type == ASTType.ROW_TYPE else []
    for child in node.children:
        if isinstance(child, ASTNode):
            found.extend(_row_nodes(child))
    return found


def _walk(nodes: list[Any]) -> list[ASTNode]:
    pending = [node for node in nodes if isinstance(node, ASTNode)]
    found = []
    while pending:
        node = pending.pop()
        found.append(node)
        pending.extend(child for child in node.children if isinstance(child, ASTNode))
    return found


class RowTypeMixin:
    """Resolve row annotations, lower row tails to bounded generics and check row sources."""

    def _row_type_from_ast(self: Any, node: ASTNode) -> SemanticType:
        tail = node.metadata.get("tail")
        if tail is not None:
            self._raise_error(
                f"Row tail '...{tail}' is only valid in the signature of a function that declares '{tail}: row'",
                node,
                code="E0314",
                help=f"Declare '[{tail}: row]' on the function, or use '{tail}' directly inside its body",
            )
        return self._row_protocol(node)

    def _row_protocol(self: Any, node: ASTNode) -> ProtocolType:
        """Return the anonymous protocol for a row, registering it once per module under its canonical text."""
        fields: dict[str, SemanticType] = {}
        for field in node.children:
            label = str(field.value)
            if label in fields:
                self._raise_error(f"Duplicate row field '{label}'", field, code="E0311")
            field_type = self._type_from_ast(field.children[0])
            if self._contains_unknown(field_type):
                self._raise_error(f"Unknown type for row field '{label}'", field, code="E0311")
            if self._contains_type_parameter(field_type):
                self._raise_error(
                    f"Row field '{label}' cannot use a type parameter",
                    field,
                    code="E0311",
                    help="Use a concrete field type, or a named protocol for a generic field",
                )
            fields[label] = field_type
        listed = ", ".join(f"{label}: {fields[label]}" for label in sorted(fields))
        name = f"{{{listed}, ...}}" if node.metadata.get("open") else f"{{{listed}}}"
        root = self.current_scope
        while root.enclosing_scope is not None:
            root = root.enclosing_scope
        symbol = root.symbols.get(name)
        if not isinstance(symbol, ProtocolSymbol):
            symbol = ProtocolSymbol(name, ProtocolType(name))
            symbol.codegen_name = name
            symbol.attributes = {
                # Only records satisfy rows, so row fields are as constant as record fields.
                label: VariableSymbol(label, field_type, is_const=True, is_initialized=True)
                for label, field_type in fields.items()
            }
            root.define(name, symbol)
        assert isinstance(symbol.type, ProtocolType)
        return symbol.type

    def _row_symbol(self: Any, row: ProtocolType) -> ProtocolSymbol:
        symbol = self.current_scope.lookup(row.name) or self._lookup_symbol_by_codegen_name(row.name)
        assert isinstance(symbol, ProtocolSymbol)
        return symbol

    def _validate_row_conformance(self: Any, row: ProtocolType, value_type: SemanticType, node: ASTNode | None) -> None:
        """Only a record with every row field, of the same type, satisfies a row; a closed row allows no extras."""
        actual = value_type.base if isinstance(value_type, GenericType) else value_type
        if not isinstance(actual, RecordType):
            kind = (
                "a class"
                if isinstance(actual, ClassType)
                else "a union"
                if isinstance(actual, UnionType)
                else "another row"
                if is_row_type(actual)
                else "a protocol value"
                if isinstance(actual, ProtocolType)
                else "not a record"
            )
            self._raise_error(
                f"Type '{value_type}' does not satisfy row type '{row}': it is {kind}",
                node,
                code="E0301",
                note="Only records satisfy row types",
                help="Pass a record value, or use a row tail '...R' to keep the caller's type",
            )
        record = self.current_scope.lookup(actual.name) or self._lookup_symbol_by_codegen_name(actual.name)
        if not isinstance(record, RecordSymbol):
            self._raise_error(
                f"Another '{actual.name}' hides the record '{actual.name}' here",
                node,
                code="E0360",
                help="Give the variable or the parameter another name",
            )
        bindings = (
            dict(zip(record.type_parameters, value_type.arguments, strict=True))
            if isinstance(value_type, GenericType)
            else {}
        )
        symbol = self._row_symbol(row)
        for label, required in symbol.attributes.items():
            field = record.fields.get(label)
            if field is None:
                self._raise_error(
                    f"Record '{record.name}' has no field '{label}' required by row type '{row}'",
                    node,
                    code="E0302",
                    help=f"Add a '{label}: {required.type}' field to '{record.name}'",
                )
            assert field is not None
            field_type = self._substitute_type(field.type, bindings)
            if not self._protocol_types_match(required.type, field_type, {}):
                self._raise_error(
                    f"Record '{record.name}' field '{label}' has type '{field_type}', "
                    f"but row type '{row}' requires '{required.type}'",
                    node,
                    code="E0303",
                )
        extra = [label for label in record.fields if label not in symbol.attributes]
        if extra and _is_closed_row(row):
            self._raise_error(
                f"Record '{record.name}' has field '{extra[0]}' that closed row type '{row}' does not list",
                node,
                code="E0310",
                help="Add ', ...' to the row to accept extra fields",
            )
        self._validate_record_protocol_conformance(row, value_type, node, (), {}, error_code="E0301")

    def _lower_row_tails(self: Any) -> None:
        """Bind each `R: row` parameter to the open row its `...R` tails list and make each tail a plain `R`."""
        for node in _walk(self._ast.get("body", [])):
            owner = _FIELD_OWNERS.get(node.type)
            if owner is not None:
                self._reject_row_fields(node, owner)
            function = node.value if isinstance(node.value, ASTFunctionDeclaration) else getattr(node.value, "fn", None)
            if isinstance(function, ASTFunctionDeclaration) and ROW_KIND in function.type_parameter_bounds:
                try:
                    self._lower_function_row_tails(function, node)
                except SemanticError as error:
                    self.diagnostics.append(error)
                    # Drop the unresolved kind so later passes do not report the same bound again.
                    function.type_parameter_bounds = tuple(
                        None if bound == ROW_KIND else bound for bound in function.type_parameter_bounds
                    )

    def _reject_row_fields(self: Any, node: ASTNode, owner: str) -> None:
        for member in node.children:
            for row in _row_nodes(getattr(member.value, "declared_type", None)):
                self.diagnostics.append(
                    SemanticError(
                        f"Row types are not allowed in {owner} fields",
                        line=row.token.line if row.token else None,
                        column=row.token.column if row.token else None,
                        code="E0312",
                        help="Use a named protocol for the field, or a record type",
                    )
                )

    def _lower_function_row_tails(self: Any, function: ASTFunctionDeclaration, node: ASTNode) -> None:
        signature = [parameter.declared_type for parameter in function.params] + [function.return_type_node]
        bounds = list(function.type_parameter_bounds)
        self._push_type_parameters(function.type_parameters, function.type_parameter_bounds)
        try:
            for index, (name, bound) in enumerate(zip(function.type_parameters, bounds, strict=True)):
                if bound != ROW_KIND:
                    continue
                tails = [
                    row for type_node in signature for row in _row_nodes(type_node) if row.metadata["tail"] == name
                ]
                if not tails:
                    self._raise_error(
                        f"Row type parameter '{name}' must appear as a row tail '...{name}' in the signature",
                        node,
                        code="E0314",
                    )
                rows = sorted({self._row_protocol(tail).name for tail in tails})
                first = tails[0]
                for tail in tails:
                    tail.type = ASTType.IDENTIFIER
                    tail.value = name
                    tail.children = []
                    tail.metadata = {}
                if len(rows) > 1:
                    self._raise_error(
                        f"Every '...{name}' tail must list the same fields, got {' and '.join(rows)}",
                        first,
                        code="E0314",
                    )
                bounds[index] = rows[0]
        finally:
            self._pop_type_parameters()
        function.type_parameter_bounds = tuple(bounds)
