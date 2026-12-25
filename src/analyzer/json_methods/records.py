"""Writes the functions that turn a Json into a record, and back, as source of the module of the record."""

from __future__ import annotations

from collections.abc import Iterator
from copy import deepcopy
from typing import Any

from src.analyzer.contracts.folding import constant
from src.analyzer.contracts.names import clause_name
from src.analyzer.contracts.lowering import identifier_node
from src.analyzer.static_values import has_declared_default
from src.analyzer.symbols import RecordSymbol, qualified_codegen_name
from src.analyzer.type_parts import holds_refinement
from src.analyzer.type_system.bounds import ADDED_BOUND
from src.analyzer.types import (
    JSON,
    STRING,
    GenericType,
    MapType,
    ProtocolType,
    RecordType,
    ResultType,
    SemanticType,
    TypeParameterType,
    UnknownType,
)
from src.lexer import Lexer, TokenAnnotationTypes
from src.lexer.token import Token
from src.parser import Parser
from src.parser.generics import type_text
from src.parser.schema import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue

from src.analyzer.json_methods.functions import JSON_ERROR, JSON_METHODS, MODULE, part_of


# The metadata of a record with the type in its functions of each field that declares none, by the name of the field.
OPEN_FIELDS = "json_open_fields"


class RecordWriter:
    """Writes the functions that turn a Json into a record, and back."""

    # The module of the functions that the written ones call, and the method that reads a record.
    module = MODULE
    method = "from_json"

    def __init__(self, record: RecordSymbol, kinds: list[SemanticType], helpers: dict[str, Any]) -> None:
        self._record = record
        self._kinds = kinds
        self._helpers = helpers
        self._readers: list[ASTNode] = []

    def to_json(self, token: Token) -> list[ASTNode]:
        lines = ["    let made_: map_type = {}"]
        given: dict[str, Any] = {"map_type": MapType(STRING, JSON)}
        for index, field in enumerate(self._fields()):
            lines.append(f"    made_.set(text{index}, value.member{index}.to_json())")
            given[f"text{index}"] = given[f"member{index}"] = field.value.name
        return [self._function("to_json", self._kind(), JSON, [*lines, "    return made_"], given, token)]

    def from_json(self, token: Token) -> list[ASTNode]:
        self._readers = []
        lines, given = ["    let fields_ = try fields_of(value)"], {}
        for index, (field, kind) in enumerate(zip(self._fields(), self._kinds, strict=True)):
            name = field.value.name
            read = f"try field(type{index}, fields_, text{index})"
            if holds_refinement(kind):
                read = f"try read_field(type{index}, fields_, text{index}, {self._reader(kind, token)})"
            if has_declared_default(field):
                read = f"text{index} in fields_ ? {read} : default{index}"
                given[f"default{index}"] = field.children[0]
            lines.append(f"    let field{index}_: type{index} = {read}")
            given |= {f"type{index}": self._open_type(field, kind, token), f"text{index}": name}
        lines += self._made(given)
        kind = self._kind()
        function = self._function("from_json", JSON, ResultType(kind, RecordType(JSON_ERROR)), lines, given, token)
        return [*self._readers, function]

    def _open_type(self, field: ASTNode, kind: SemanticType, token: Token) -> ASTNode:
        """The type of the variable for a field."""
        node = identifier_node(kind, token)
        if isinstance(kind, UnknownType):
            # The default gives the type, once the record is analyzed.
            open_fields = self._record.declaration.metadata.setdefault(OPEN_FIELDS, {})  # type: ignore[union-attr]
            open_fields.setdefault(field.value.name, []).append(node)
        return node

    def _made(self, given: dict[str, Any]) -> list[str]:
        """The lines that make the record from the variables, check its invariants, and return it."""
        values = ", ".join(f"{field.value.name}: field{index}_" for index, field in enumerate(self._fields()))
        lines = [f"    let made_ = {self._record.name} {{ {values} }}"]
        for number, clause in enumerate(self._record.declaration.metadata.get("contract", ()), start=1):  # type: ignore[union-attr]
            if constant(clause.children[0], {}) is True:
                continue  # It has no function.
            given[f"clause{number}"] = clause_name(self._record.name, clause.value, number)
            given[f"broken{number}"] = f"{self._record.name} breaks its {clause.metadata['source_text']}"
            lines += [f"    if not clause{number}(made_):", f"        return Err(problem(broken{number}))"]
        return [*lines, "    return Ok(made_)"]

    def _fields(self) -> list[ASTNode]:
        return self._record.declaration.children  # type: ignore[union-attr]

    def _kind(self) -> SemanticType:
        arguments = tuple(TypeParameterType(name) for name in self._record.type_parameters)
        return GenericType(self._record.type, arguments) if arguments else self._record.type

    def _reader(self, kind: SemanticType, token: Token) -> str:
        """Write the function that reads a type with a refinement inside, and return the name for it in the source."""
        given: dict[str, Any] = {"type0": kind.wide}
        if kind.wide is not None:
            given["convert"] = kind.symbol  # type: ignore[attr-defined]
            body = "checked(convert(try converted(type0, value)))"
        elif (part := part_of(kind)) is not None:
            given["type0"] = part[1]
            function = {"option": "read_option", "list": "read_items", "map": "read_entries"}[part[0]]
            read = self._reader(part[1], token) if holds_refinement(part[1]) else "converted(type0)"
            body = f"{function}(type0, value, {read})"
        else:
            given["type0"] = kind
            body = "converted(type0, value)"
        name = f"reader{len(self._readers)}_"
        made = self._function(
            f"{self.method}{name}", JSON, ResultType(kind, RecordType(JSON_ERROR)), [f"    return {body}"], given, token
        )
        self._readers.append(made)
        return name

    def _function(
        self,
        method: str,
        taken: SemanticType,
        returns: SemanticType,
        body: list[str],
        given: dict[str, Any],
        token: Token,
    ) -> ASTNode:
        source = ["fn made(value: string):", *body]
        node = Parser(Lexer("<derive>", source).tokenize(), source).parse()["body"][0]
        for statement in node.children:
            for item in _walk(statement):
                item.token = token
                self._complete(item, given, token)
        parameters = self._record.type_parameters
        bounds = [
            identifier_node(own, token) if isinstance(own, str) else own
            for own in self._record.type_parameter_bounds or (None,) * len(parameters)
        ]
        value = ASTTypeValue(
            "$value", TokenAnnotationTypes.OBJECT, declared_type=identifier_node(taken, token), has_annotation=True
        )
        protocol = JSON_METHODS[method if method == "to_json" else self.method][0]
        bound = identifier_node(protocol, token)
        bound.metadata["bound_type"] = ProtocolType(qualified_codegen_name(self.module, protocol))
        bound.metadata[ADDED_BOUND] = True
        node.value = ASTFunctionDeclaration(
            f"{self._record.name}${method}",
            [value],
            TokenAnnotationTypes.OBJECT,
            None,
            identifier_node(returns, token),
            parameters,
            tuple(
                bound
                if own is None
                else ASTNode(
                    ASTType.BOUND_LIST,
                    f"{type_text(own)} & {protocol}",
                    [*(own.children if own.type == ASTType.BOUND_LIST else [own]), bound],
                    token,
                )
                for own in bounds
            ),
        )
        node.token = token
        return node

    def _complete(self, node: ASTNode, given: dict[str, Any], token: Token) -> None:
        """Put the types, the texts and the defaults in the place of the names that stand for them."""
        if isinstance(node.value, ASTDeclaration):
            node.value.name = f"${node.value.name}"
            if node.value.type_name is not None:
                node.value.declared_type = _type_node(given[node.value.type_name], token)
                node.value.type_name = None
            return
        if node.type == ASTType.RECORD_LITERAL:
            node.metadata["contract_checked"] = True  # The function reports the invariant that does not hold.
        elif node.type == ASTType.CALL_EXPRESSION:
            if node.children and str(node.children[0].value).startswith("type"):
                node.metadata["type_arguments"] = (_type_node(given[node.children.pop(0).value], token),)
            if node.value == "convert":
                node.value, node.metadata = "from", {"resolved_symbol": given["convert"]}
            elif str(node.value).startswith("reader"):
                node.value = f"{self._record.name}${self.method}{node.value}"
            elif str(node.value) in given:
                node.value = given[str(node.value)]
                if self._record.type_parameters:
                    names = self._record.type_parameters
                    node.metadata["type_arguments"] = tuple(identifier_node(name, token) for name in names)
            elif helper := self._helpers.get(qualified_codegen_name(self.module, str(node.value))):
                node.metadata["resolved_symbol"] = helper
        elif node.type == ASTType.CLASS_MEMBER_ACCESS:
            name = str(node.value)
            node.value = given[name] if name.startswith("member") else f"${name}"
        elif node.type == ASTType.IDENTIFIER:
            name = str(node.value)
            if name.startswith("text") or name.startswith("broken"):
                node.type, node.value = ASTType.STRING_LITERAL, given[name]
            elif name.startswith("default"):
                default = deepcopy(given[name])
                node.type, node.value, node.children = default.type, default.value, default.children
                node.token, node.metadata = default.token, default.metadata
            elif name.startswith("reader"):
                node.value = f"{self._record.name}${self.method}{name}"
            else:
                node.value = f"${name}"


def _type_node(kind: SemanticType | ASTNode, token: Token) -> ASTNode:
    return kind if isinstance(kind, ASTNode) else identifier_node(kind, token)


def _walk(root: ASTNode) -> Iterator[ASTNode]:
    pending: list[Any] = [root]
    while pending:
        node = pending.pop()
        children = [*node.children, *(item for item in (node.value,) if isinstance(item, ASTNode))]
        yield node
        pending.extend(children)  # Not those of a default that took the place of a name, which stay as they are.
