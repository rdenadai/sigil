"""The methods that `@derive(...)` writes from the fields of a class, and the order and arithmetic that it gives a
record or an enum.

A method is written as source and added to the class, so every later stage reads it like one of the program. Its nodes
have the position of the protocol in the attribute, where an error about the method points.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

from src.analyzer.core_methods import ARITHMETIC, NEW_FROM_FIELDS
from src.analyzer.json_methods import JSON_METHODS, JSON_PROTOCOLS
from src.analyzer.schema import SemanticError
from src.analyzer.static_values import has_declared_default
from src.analyzer.symbols import ClassSymbol, EnumSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import EnumType, GenericType, RecordType, SemanticType
from src.lexer import Lexer
from src.lexer.token import Token
from src.parser import Parser
from src.parser.decorators.statements import DERIVE
from src.parser.schema import ASTNode, ASTType

# The methods that each protocol needs. `Hashable` extends `Equatable`.
METHODS = {
    "Stringable": ("to_string",),
    "Equatable": ("equals",),
    "Hashable": ("equals", "hash"),
    "Comparable": ("compare",),
    "Cloneable": ("clone",),
    "Addable": ("add",),
    "Subtractable": ("subtract",),
    "Negatable": ("negate",),
    "Default": ("default",),
}
# The protocol that a field needs for each method.
_FIELD_PROTOCOL = {methods[-1]: protocol for protocol, methods in METHODS.items()}
# The author says what the product of two values with several fields is.
_WRITTEN = {"Multipliable", "Divisible"}
# These make an object of the class that has them.
_MAKES = {*ARITHMETIC, "default"}
# A subclass can say these again. The others compare two objects, for which one class of the hierarchy decides.
_OVERRIDDEN = {"to_string", "clone"}


def _fields(symbol: ClassSymbol) -> list[tuple[ClassSymbol, ASTNode]]:
    """Return the fields of an object with the classes that declare them: those of each base in order, then its own."""
    found: dict[str, tuple[ClassSymbol, ASTNode]] = {}
    for base in symbol.bases:
        if (owner := symbol.owner(base)) is not None:
            for declaring, field in _fields(owner):
                found.setdefault(field.value.name, (declaring, field))
    for member in getattr(symbol.declaration, "children", ()):
        if member.type == ASTType.CLASS_ATTRIBUTE and not member.value.is_static:
            found.setdefault(member.value.name, (symbol, member))
    return list(found.values())


def _body(method: str, name: str, fields: list[str]) -> list[str]:
    if method == "to_string":
        shown = ", ".join(f"{field}: {{self.{field}}}" for field in fields)
        return [f"return `{name} \\{{ {shown} \\}}`" if fields else f"return '{name} {{}}'"]
    if method == "equals":
        return ["return " + (" and ".join(f"self.{field}.equals(other.{field})" for field in fields) or "true")]
    if method == "hash":
        parts = "".join(f"self.{field}.hash()," for field in fields)
        return [f"let hashes = ({parts})", "return hashes.hash()"] if fields else ["return 0"]
    if method == "clone":
        return [f"return from_fields({', '.join(f'self.{field}.clone()' for field in fields)})"]
    if method == "default":
        return ["return from_fields()"]
    if method in ARITHMETIC:
        call = "{0}.negate()" if method == "negate" else "{0}." + method + "(other.{1})"
        return [f"return from_fields({', '.join(call.format(f'self.{field}', field) for field in fields)})"]
    lines = []
    for index, field in enumerate(fields[:-1]):
        lines += [f"let order{index} = self.{field}.compare(other.{field})"]
        lines += [f"if order{index} != 0:", f"    return order{index}"]
    return [*lines, f"return self.{fields[-1]}.compare(other.{fields[-1]})" if fields else "return 0"]


_SIGNATURES = {
    "to_string": "(self) -> string",
    "equals": "(self, other: Self) -> bool",
    "hash": "(self) -> int64",
    "compare": "(self, other: Self) -> int32",
    "clone": "(self) -> Self",
    "add": "(self, other: Self) -> Self",
    "subtract": "(self, other: Self) -> Self",
    "negate": "(self) -> Self",
    "default": "() -> Self",
}


def _written(method: str, name: str, fields: list[str], token: Token, *, overrides: bool) -> ASTNode:
    """Return the declaration of a derived method."""
    kind = "static fn" if method == "default" else "override fn" if overrides else "fn"
    header = f"    pub {kind} {method}{_SIGNATURES[method]}:"
    lines = ["class Derived:", header, *(f"        {line}" for line in _body(method, name, fields))]
    node = Parser(Lexer("<derive>", lines).tokenize(), lines).parse()["body"][0].children[0]
    pending = [node]
    while pending:
        item = pending.pop()
        item.token = token
        if item.type == ASTType.CALL_EXPRESSION:
            if item.value == "from_fields":
                item.value = NEW_FROM_FIELDS
                item.metadata["fields"] = fields
                if method == "default":
                    item.metadata["default_fields"] = ()
            else:
                # The operation of the type of the field, whatever other method its class gives this name.
                item.metadata["core_operation"] = True
        pending.extend(item.children)
    node.metadata["derived"] = _FIELD_PROTOCOL[method]
    return node


class DeriveAnalyzerMixin:
    """Write the derived methods of the module, and check that each field has the protocol."""

    def _add_derived_methods(self: Any) -> None:
        classes = [(symbol, node) for symbol, node in self.declared_classes() if DERIVE in node.metadata]
        # A base has a shorter resolution order, so its own derived methods exist by then.
        for symbol, node in sorted(classes, key=lambda item: len(item[0].mro)):
            tokens: dict[str, Token] = {}
            for name in node.metadata[DERIVE]:
                self._check_derived_name(name, node.metadata[DERIVE])
                for method in METHODS[name.value]:
                    tokens.setdefault(method, name.token)
            own = {member.value.fn.name for member in node.children if member.type == ASTType.CLASS_METHOD}
            if "hash" in tokens and "equals" in own and "hash" not in own:
                self._raise_error(
                    f"'{symbol.name}' declares 'equals', so its 'hash' cannot be derived",
                    ASTNode(ASTType.IDENTIFIER, token=tokens["hash"]),
                    code="E0410",
                    note="Two equal objects need equal hashes, and the derived 'hash' reads every field",
                    help="Declare `fn hash(self) -> int64` from the fields that 'equals' compares",
                )
            fields = [member.value.name for _, member in _fields(symbol)]
            for method, token in tokens.items():
                if method in own:
                    continue
                base = self._class_with_method(symbol, method)
                if base is not None and method not in _OVERRIDDEN:
                    self._raise_error(
                        f"'{symbol.name}' cannot derive '{method}', which it inherits from '{base}'",
                        ASTNode(ASTType.IDENTIFIER, token=token),
                        code="E0410",
                        note=f"The inherited '{method}' gives an object of '{base}', and an override keeps its signature"
                        if method in _MAKES
                        else "Objects of both classes compare with each other, so one class decides for them",
                        help=f"Derive it in '{base}' only"
                        if method == "default"
                        else f"Derive it in '{base}' only, or declare `override fn {method}` with its signature",
                    )
                if method in _MAKES and symbol.is_abstract:
                    self._raise_error(
                        f"'{symbol.name}' is abstract, so '{method}' cannot make an object of it",
                        ASTNode(ASTType.IDENTIFIER, token=token),
                        code="E0410",
                        help="Derive it in each subclass"
                        if method == "default"
                        else f"Declare '{method}' with the body `pass`, and write it in each subclass",
                    )
                if method == "clone" and symbol.is_abstract:
                    self._raise_error(
                        f"'{symbol.name}' is abstract, so it has no objects to copy",
                        ASTNode(ASTType.IDENTIFIER, token=token),
                        code="E0410",
                        help=f"Require `fn clone(self) -> {symbol.name}` with the body `pass`, and derive Cloneable "
                        "in each subclass",
                    )
                node.children.append(_written(method, symbol.name, fields, token, overrides=base is not None))

    @staticmethod
    def _class_with_method(symbol: ClassSymbol, method: str) -> str | None:
        """Return the nearest base class that declares a method."""
        for name in symbol.mro[1:]:
            owner = symbol.owner(name)
            for member in getattr(owner.declaration, "children", ()) if owner is not None else ():
                if member.type == ASTType.CLASS_METHOD and member.value.fn.name == method:
                    return name
        return None

    def _check_derived_name(self: Any, name: ASTNode, names: tuple[ASTNode, ...], *, known: bool = False) -> None:
        if known or name.value in METHODS:
            if name is not next(other for other in names if other.value == name.value):
                self._raise_error(
                    f"'{name.value}' is already in this @derive", name, code="E0410", help="Remove one of the two"
                )
            return
        self._raise_error(
            f"'{name.value}' cannot be derived",
            name,
            code="E0410",
            note="A type decides what the product or the quotient of two of its values is"
            if name.value in _WRITTEN
            else None,
            help=f"Import it: `from {JSON_METHODS[JSON_PROTOCOLS[name.value]][2]} import {name.value}`"
            if name.value in JSON_PROTOCOLS
            else f"The protocols are {', '.join(METHODS)}",
        )

    def _check_derived_fields(self: Any, node: ASTNode, symbol: ClassSymbol) -> None:
        """Report the first field that lacks a protocol which the class derives."""
        for member in node.children:
            if (protocol := member.metadata.get("derived")) is None:
                continue
            for owner, field in _fields(symbol):
                if protocol == "Default" and has_declared_default(field):
                    continue
                attribute = owner.attributes.get(field.value.name)
                if attribute is None:  # Its declaration is an error, so no method of the derive can read it.
                    self._failed_derives.add(id(symbol))
                    continue
                bindings = self._base_type_bindings(symbol, symbol.name_of_base(owner))
                kind = self._substitute_type(attribute.type, bindings)
                self._writing_derived = True
                try:
                    problem = self._field_problem(protocol, kind)
                finally:
                    self._writing_derived = False
                if problem is not None:
                    self._report_field(symbol, field, problem, protocol, None if owner is symbol else member)

    def _report_field(
        self: Any, symbol: object, field: ASTNode, problem: tuple, protocol: str, position: ASTNode | None
    ) -> None:
        note, help_text = problem
        self._failed_derives.add(id(symbol))
        self._raise_error(
            f"'{getattr(symbol, 'name', '')}' cannot derive {protocol}: the field '{field.value.name}' does not have it",
            position or field,
            code="E0410",
            note=note,
            help=help_text,
        )

    def _field_problem(self: Any, protocol: str, kind: SemanticType) -> tuple[str | None, str | None] | None:
        """Say why a value of a type does not have a protocol, or return None when it has it."""
        if protocol == "Comparable":
            problem = self._order_problem(kind)
            return problem and (problem[0] or f"Values of type {kind} have no order", problem[1])
        if (method := METHODS[protocol][0]) in ARITHMETIC:
            problem = self._arithmetic_problem(kind, method)
            return problem and (problem[0] or f"Values of type {kind} have no '{method}'", problem[1])
        if protocol == "Default":
            return self._default_problem(kind)
        if protocol == "Cloneable":
            return self._clone_problem(kind)
        if protocol == "Stringable":
            text = self._text_problem(kind)
            return (text, None) if text else None
        if self._has_equality(kind, hashed=protocol == "Hashable"):
            return None
        action = "hashed" if protocol == "Hashable" else "compared"
        return self._equality_problem(kind) or f"Values of type {kind} cannot be {action}", None

    # A derived method of a generic class exists for the type arguments whose fields have the protocol.

    def _derived_problem(self: Any, kind: SemanticType, method: str) -> tuple[str | None, str | None] | None:
        """Say why the type arguments of a class do not give it a method that it derives."""
        symbol = self._type_symbol(kind.base if isinstance(kind, GenericType) else kind)
        # The specialization of a class checks the text of its fields. A class without its type arguments is open.
        if not isinstance(symbol, ClassSymbol) or method == "to_string" or (kind, method) in self._derived_checks:
            return None
        if symbol.type_parameters and not isinstance(kind, GenericType) or id(symbol) in self._failed_derives:
            return None
        owner_name = self._method_owner(symbol, method)
        owner = symbol.owner(owner_name) if owner_name is not None else None
        if owner is None or not isinstance(declaration := owner.methods[method].declaration, ASTNode):
            return None
        if (protocol := declaration.metadata.get("derived")) is None:
            return None
        if method == "default":
            return self._derived_default_problem(kind, symbol)
        self._derived_checks.add((kind, method))
        try:
            for holder, field in _fields(owner):
                declared = holder.attributes.get(field.value.name)
                if declared is None or not self._contains_type_parameter(declared.type):
                    continue
                bindings = self._base_type_bindings(symbol, symbol.name_of_base(holder), kind)
                if problem := self._field_problem(protocol, self._substitute_type(declared.type, bindings)):
                    return f"Field '{holder.name}.{field.value.name}': {problem[0]}", problem[1]
        finally:
            self._derived_checks.discard((kind, method))
        return None

    def _undeclared_fields(
        self: Any, kind: SemanticType, symbol: ClassSymbol
    ) -> Iterator[tuple[str, ClassSymbol, SemanticType]]:
        """Return the fields of a class whose declarations give no default, with the classes that declare them."""
        for holder, field in _fields(symbol):
            if not has_declared_default(field) and (declared := holder.attributes.get(field.value.name)) is not None:
                bindings = self._base_type_bindings(symbol, symbol.name_of_base(holder), kind)
                yield field.value.name, holder, self._substitute_type(declared.type, bindings)

    def _require_derived(self: Any, kind: SemanticType, method: str, node: ASTNode | None, code: str) -> None:
        """Reject the use of a derived method that the type arguments of a class do not have."""
        if (problem := self._derived_problem(kind, method)) is not None:
            self._raise_error(f"'{kind}' has no '{method}'", node, code=code, note=problem[0], help=problem[1])

    # Records and enums.

    def _layout_derives(self: Any, kind: SemanticType, protocol: str = "Comparable") -> Any:
        """Return the record or the enum of a type that derives a protocol, or None."""
        base = kind.base if isinstance(kind, GenericType) else kind
        symbol = kind.symbol if isinstance(kind, EnumType) else None
        if isinstance(base, RecordType):
            symbol = self._type_symbol(base)
        names = symbol.declaration.metadata.get(DERIVE, ()) if isinstance(symbol, (RecordSymbol, EnumSymbol)) else ()
        return symbol if any(name.value == protocol for name in names) else None

    def _layout_fields(self: Any, kind: SemanticType) -> Iterator[tuple[str, SemanticType]]:
        if isinstance(kind, EnumType):
            for variant in kind.variants():
                for name, part in kind.fields(variant).items():
                    yield f"{variant}.{name}", part
        else:
            base = kind.base if isinstance(kind, GenericType) else kind
            for name, part in zip(self._type_symbol(base).fields, self._record_field_types(kind), strict=True):
                yield f"{base.name}.{name}", part

    def _layout_problem(self: Any, kind: SemanticType, protocol: str) -> tuple[str, str | None] | None:
        """Say which field keeps a record or an enum from what it derives, or return None when it has it."""
        if (kind, protocol) in self._derived_checks or id(self._layout_derives(kind, protocol)) in self._failed_derives:
            return None  # A type that contains itself has no more parts to check, and a failed one is reported.
        self._derived_checks.add((kind, protocol))
        try:
            for name, part in self._layout_fields(kind):
                if (problem := self._field_problem(protocol, part)) is not None:
                    return f"Field '{name}': {problem[0]}", problem[1]
        finally:
            self._derived_checks.discard((kind, protocol))
        return None

    def _check_derived_layouts(self: Any, nodes: Iterable[ASTNode]) -> None:
        for node in nodes:
            if DERIVE not in node.metadata or node.type not in {ASTType.RECORD_DECLARATION, ASTType.ENUM_DECLARATION}:
                continue
            symbol = self.current_scope.lookup(node.value)
            if id(symbol) in self._failed_derives:
                continue
            try:
                self._check_derived_layout(node, symbol)
            except SemanticError as error:
                self.diagnostics.append(error)

    def _check_derived_layout(self: Any, node: ASTNode, symbol: RecordSymbol | EnumSymbol) -> None:
        noun = "record" if isinstance(symbol, RecordSymbol) else "enum"
        self._check_json_layout(node, symbol)
        for name in node.metadata[DERIVE]:
            self._check_derived_name(name, node.metadata[DERIVE])
            makes = METHODS[name.value][0] in _MAKES
            if makes and noun == "enum":
                self._raise_error(
                    f"An enum cannot derive {name.value}",
                    name,
                    code="E0410",
                    note="No variant is the natural default"
                    if name.value == "Default"
                    else "Two values can hold different variants, which have no common fields",
                    help="Write a function that gives the variant"
                    if name.value == "Default"
                    else "Write a function that says what each pair of variants gives",
                )
            if not makes and name.value != "Comparable":
                self._raise_error(
                    f"Every {noun} is {name.value} already",
                    name,
                    code="E0410",
                    help="Remove it: a record derives only Comparable, Addable, Subtractable, Negatable, and Default"
                    if noun == "record"
                    else "Remove it: an enum derives only Comparable",
                )
        records = symbol.variants.values() if isinstance(symbol, EnumSymbol) else (symbol,)
        self._writing_derived = True
        try:
            for name in node.metadata[DERIVE]:
                for record in records:
                    for field in record.declaration.children:
                        if name.value == "Default" and has_declared_default(field):
                            continue
                        declared: VariableSymbol | None = record.fields.get(field.value.name)
                        if declared is None:
                            continue  # The type of the field is an error itself.
                        if problem := self._field_problem(name.value, declared.type):
                            self._report_field(symbol, field, problem, name.value, None)
        finally:
            self._writing_derived = False

    # The body of a derived method that makes an object.

    def _visit_new_from_fields(self: Any, node: ASTNode) -> ASTNode:
        """Analyze the object that a derived method makes, without running a constructor.

        A `clone` has the values of an object that is valid. The result of an operation can break the condition of
        a refined field, so it is checked.
        """
        if "default_fields" in node.metadata:
            return self._visit_default_object(node)
        kind = self.current_scope.lookup("self").type
        for index, (name, value) in enumerate(zip(node.metadata["fields"], node.children, strict=True)):
            field = self._member_type(self._class_stack[-1], kind, name)
            if field.wide is not None and value.children[0].children[0].value in ARITHMETIC:
                check = field.symbol.check
                value = ASTNode(ASTType.CALL_EXPRESSION, check.name, [value], node.token, {"resolved_symbol": check})
            node.children[index] = self.visit(value)
        self._record_type(node, kind)
        return node

    def _visit_default_object(self: Any, node: ASTNode) -> ASTNode:
        """Analyze the object of a derived `default`: the fields whose declarations give no default get that of a type."""
        kind, symbol = self._declaring_class_type(), self._class_stack[-1]
        fields = {name: part for name, _, part in self._undeclared_fields(kind, symbol)}
        node.metadata["default_fields"] = tuple(fields)
        node.children = [self._default_node(part, node.token) for part in fields.values()]
        self._record_type(node, kind)
        return node


__all__ = ["METHODS", "DeriveAnalyzerMixin"]
