"""The text of a value: what `print(x)`, `string(x)`, `{x}` and `x.to_string()` accept.

Every value has a text, except the ones that only do something: functions, iterators, tasks and handles. A class
gives its own with `to_string`, and its name stands for it otherwise.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.core_methods import ARITHMETIC, DERIVED
from src.analyzer.core_protocols import STRINGABLE
from src.analyzer.iterables import as_list
from src.analyzer.json_methods import JSON_STATIC
from src.analyzer.schema import FollowOnError, TypeMismatchError
from src.analyzer.static_values import STATIC_METHODS
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, RecordSymbol
from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    FLOAT32,
    FLOAT64,
    INT64,
    NONE,
    STRING,
    ArrayType,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    JunctionType,
    MapType,
    OptionType,
    ProtocolType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
    can_cast,
    is_printable,
    is_json,
)
from src.lexer import TokenAnnotationTypes
from src.parser.schema import ASTNode, ASTType

# The methods that a type can have from the compiler.
PROVIDED_METHODS = frozenset(
    {"to_string", "len", "equals", "hash", "compare", "iter", "reversed", "contains", "get", "clone", *ARITHMETIC}
)

TEXT_HELP = "Declare it as `fn to_string(self) -> string`"


def base_type(kind: SemanticType) -> SemanticType:
    return kind.base if isinstance(kind, GenericType) else kind


def stringable_signature(method: FunctionSymbol | None) -> FunctionType | None:
    if method is None or method.is_static or not isinstance(method.type, FunctionType):
        return None
    # An instance method may leave `self` implicit; its signature then has no parameters.
    signature = method.type
    return signature if signature.parameter_names in {(), ("self",)} and signature.returns == STRING else None


def is_sized(kind: SemanticType) -> bool:
    return kind == STRING or isinstance(kind, (ArrayType, CollectionType, MapType, TupleType))


def text_parts(kind: SemanticType) -> tuple[SemanticType, ...] | None:
    """Return the types of the values that the text of a built-in type shows, or None for a type without a text."""
    if is_json(kind):
        return ()  # It contains itself, and no value whose text a program decides.
    if isinstance(kind, OptionType):
        return (kind.inner,)
    if isinstance(kind, ResultType):
        return (kind.success, kind.error)
    if isinstance(kind, MapType):
        return (kind.key, kind.value)
    if isinstance(kind, TupleType):
        return kind.elements
    if isinstance(kind, UnionType):
        return kind.members
    return (kind.element,) if isinstance(kind, (ArrayType, CollectionType)) else None


def _shown_parts(kind: EnumType, name: str) -> dict[str, SemanticType]:
    """Return a type with a text for each part of an unknown type argument that has one if the argument has.

    A list or a tuple has a text only when its elements have one. A class shows its name, whatever its arguments are.
    """
    variant = kind.symbol.variants[name]
    solution = variant.solve(kind.arguments)
    whole = (part for argument in variant.results() for part in component_types(argument))
    if solution is None or any(isinstance(part, (GenericType, EnumType)) for part in whole):
        return {}
    return dict.fromkeys(solution.parts.values(), STRING)


_ONLY_VARIABLE = "only a variable of that type has a text"


class TextAnalyzerMixin:
    """Decide which values have a text, and where it comes from."""

    def _text_method(self: Any, kind: SemanticType) -> FunctionSymbol | None:
        """Return the `to_string` that a class or protocol declares, whatever its signature is."""
        base = base_type(kind)
        if not isinstance(base, (ClassType, ProtocolType)):
            return None
        symbol = self._type_symbol(base)
        if isinstance(symbol, ProtocolSymbol):
            return symbol.methods.get("to_string")
        return self._find_method(symbol, "to_string") if isinstance(symbol, ClassSymbol) else None

    def _text_problem(self: Any, kind: SemanticType, seen: set[SemanticType] | None = None) -> str | None:
        """Say why a value has no text, or return None when it has one.

        The first problem ends the search, so a type that was seen has none, or its search continues above.
        """
        seen = set() if seen is None else seen
        kind = kind.wide or kind
        if kind == NONE or is_printable(kind) or isinstance(kind, UnknownType) or kind in seen:
            return None
        if isinstance(kind, TypeParameterType):
            signature = stringable_signature(self._bound_method(kind, "to_string"))
            if self._writing_derived or signature is not None and not signature.effects:
                return None
            return f"'{kind}' can be a type without a text"
        base = base_type(kind)
        if isinstance(base, (ClassType, ProtocolType)):
            method = self._text_method(kind)
            if method is None:
                if isinstance(base, ProtocolType):
                    self._shown_protocols.add(base.name)
                return None
            signature = stringable_signature(method)
            if signature is None:
                return f"'{base}.to_string' does not have the signature of a text method"
            effects = ", ".join(sorted(signature.effects))
            if not effects:
                return None
            advice = _ONLY_VARIABLE if isinstance(base, ClassType) else "call it and show its result"
            return f"'{base}.to_string' performs {effects}: {advice}"
        if isinstance(base, RecordType) or isinstance(kind, EnumType):
            seen.add(kind)
        if isinstance(base, RecordType):
            symbol = self._type_symbol(base)
            if not isinstance(symbol, RecordSymbol):
                return f"{kind} values have no text"
            bindings = dict(zip(symbol.type_parameters, kind.arguments)) if isinstance(kind, GenericType) else {}
            for name, field in symbol.fields.items():
                if problem := self._text_problem(self._substitute_type(field.type, bindings), seen):
                    return f"Field '{base}.{name}': {problem}"
            return None
        if isinstance(kind, EnumType):
            shown = all(self._text_problem(argument, seen) is None for argument in kind.arguments)
            for name in kind.variants():
                given = _shown_parts(kind, name) if shown else {}
                for field_name, field_type in kind.fields(name).items():
                    field_type = self._substitute_type(field_type, given)
                    if problem := self._text_problem(field_type, seen):
                        return f"Field '{kind.symbol.name}.{name}.{field_name}': {problem}"
            return None
        parts = text_parts(kind)
        if isinstance(kind, JunctionType) and self._junction_printable(kind):
            return None
        if isinstance(kind, FunctionType):
            return "A function has no text"
        if parts is None:
            return f"{kind} values have no text"
        return next((problem for part in parts if (problem := self._text_problem(part, seen))), None)

    def _bound_method(self: Any, kind: TypeParameterType, name: str) -> FunctionSymbol | None:
        """Return the method that the bound of a type parameter requires."""
        bound = self._type_parameter_bound_type(kind.name)
        protocol = self._type_symbol(base_type(bound)) if bound is not None else None
        return protocol.methods.get(name) if isinstance(protocol, ProtocolSymbol) else None

    def _depends_on_type_parameter(self: Any, kind: SemanticType) -> bool:
        return self._contains_type_parameter(kind) or self._unbound_associated_type(kind) is not None

    def _defer_text(self: Any, node: ASTNode, kind: SemanticType) -> None:
        """Leave the text of a value of a generic body to the calls that specialize it."""
        node.metadata["deferred_print_argument_type"] = kind
        self._shows_type_parameters = True

    def _note_reported(self: Any, kind: SemanticType) -> None:
        """Note a value that a failed assertion shows if it has a text."""
        if self._depends_on_type_parameter(kind):
            self._shows_type_parameters = True
        else:
            self._text_problem(kind)

    def _require_text(
        self: Any, kind: SemanticType, node: ASTNode, message: str, code: str = "E0307", value: ASTNode | None = None
    ) -> None:
        """Reject a value without a text. The text of what a call that returns None gives is a mistake, too."""
        nothing = kind == NONE and value is not None and not _names_place(value)
        problem = "A call that returns None gives no value" if nothing else self._text_problem(kind)
        if problem is None:
            return
        self._raise_error(
            message,
            node,
            TypeMismatchError,
            code=code,
            note=problem,
            help=TEXT_HELP if "to_string" in problem and "signature" in problem else None,
        )

    def _render_effectful_text(self: Any, node: ASTNode, kind: SemanticType) -> bool:
        """Turn a value whose `to_string` performs an effect into the template `{value}`, which can perform it."""
        method = self._text_method(kind)
        signature = stringable_signature(method)
        if signature is None or not signature.effects or not isinstance(base_type(kind), ClassType):
            return False
        if node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._raise_error(
                f"'{base_type(kind)}.to_string' performs {', '.join(sorted(signature.effects))}, so its value needs a name",
                node,
                code="E0307",
                help="Assign the value to a variable first",
            )
        value = _move(node, ASTType.STRING_TEMPLATE, None)
        self._record_type(value, kind)
        self._called_methods[id(value)] = method
        self._check_effects(signature.effects, value)
        self._record_type(node, STRING)
        return True

    def _wrap_text(self: Any, node: ASTNode, kind: SemanticType) -> None:
        """Turn a part of a template into `string(part)`."""
        value = _move(node, ASTType.CAST_EXPRESSION, TokenAnnotationTypes.STRING)
        self._record_type(value, kind)
        if self._depends_on_type_parameter(kind):
            self._defer_text(node, kind)
        self._record_type(node, STRING)

    def _visit_text_cast(self: Any, node: ASTNode) -> bool:
        """Analyze `string(value)` of a value that is not a scalar, or return False."""
        operand = node.children[0]
        kind = self._node_type(operand)
        if can_cast(kind, STRING) or isinstance(kind, UnknownType):
            return False
        if self._depends_on_type_parameter(kind):
            self._defer_text(node, kind)
        elif self._render_effectful_text(operand, kind):
            pass
        else:
            self._require_text(kind, node, f"Cannot cast {kind} to string", "E0300", operand)
        self._record_type(node, STRING)
        return True

    def _check_specialized_text(self: Any, body_node: ASTNode, kind: SemanticType, call_node: ASTNode) -> None:
        """Check a value of a generic body once the call that specializes it gives its type."""
        try:
            self._check_text_of_specialization(body_node, kind, call_node)
        except TypeMismatchError as error:
            note = error.note and error.note.replace(_ONLY_VARIABLE, "a generic body cannot perform it")
            position = (note, call_node.token.line, call_node.token.column)
            if any((known.note, known.line, known.column) == position for known in self.diagnostics):
                raise FollowOnError("The call has this error already") from error
            error.note = note
            raise

    def _check_text_of_specialization(self: Any, body_node: ASTNode, kind: SemanticType, call_node: ASTNode) -> None:
        if body_node.type == ASTType.CAST_EXPRESSION:
            if not self._depends_on_type_parameter(kind):
                self._require_text(kind, call_node, f"Cannot cast {kind} to string", "E0300")
        elif body_node.value == "to_string":
            if not self._depends_on_type_parameter(kind):
                self._require_text(kind, call_node, f"Type '{kind}' has no text")
        elif kind != NONE:
            self._validate_print_argument_type(kind, call_node)

    def _visit_provided_method(self: Any, node: ASTNode, receiver: object, kind: Any) -> ASTNode | None:
        """Analyze `x.to_string()`, `x.len()`, `x.hash()`, `x.iter()` and the others of the compiler."""
        member = node.children[0] if node.children else None
        if member is None or member.type != ASTType.CALL_EXPRESSION:
            return None
        if member.value not in PROVIDED_METHODS and member.value != "to_json":
            return None
        if isinstance(receiver, ClassSymbol) and node.value != "self":
            return None
        if member.value == "to_json":
            return self._visit_to_json(node, member, kind)
        if member.value in DERIVED and node.value != "self":
            self._require_derived(kind, member.value, member, "E0305")
        if member.value in {"equals", "hash", "compare"}:
            return self._visit_equality_method(node, member, kind)
        if member.value in ARITHMETIC:
            return self._visit_arithmetic_method(node, member, kind)
        if member.value == "clone":
            return self._visit_clone_method(node, member, kind)
        if member.value in {"iter", "reversed"}:
            return self._visit_iteration_method(node, member, kind)
        if member.value in {"contains", "get"}:
            listed = as_list(kind)
            return self._visit_builtin_member(node, receiver, listed) if listed is not kind else None
        if member.value == "len":
            if not isinstance(kind, TupleType):
                return None
            returns: SemanticType = INT64
        else:
            if isinstance(kind, (TypeParameterType, UnknownType)) or not isinstance(kind, SemanticType):
                return None
            if member.children and kind in {FLOAT32, FLOAT64}:
                return self._visit_builtin_member(node, receiver, kind)
            if self._text_method(kind) is not None or self._declares_member(kind, "to_string"):
                return None
            if self._depends_on_type_parameter(kind):
                self._defer_text(member, kind)
            else:
                self._require_text(kind, member, f"Type '{kind}' has no text")
            returns = STRING
        if member.children:
            self._raise_error(f"{member.value} expects no arguments", member, code="E0306")
        member.metadata["provided_method"] = kind
        self._record_type(member, returns)
        self._record_type(node, returns)
        return node

    def _declares_member(self: Any, kind: SemanticType, name: str) -> bool:
        symbol = self._type_symbol(base_type(kind)) if hasattr(base_type(kind), "name") else None
        if isinstance(symbol, ClassSymbol):
            return self._find_attribute(symbol, name) is not None
        return name in getattr(symbol, "fields", ()) or name in getattr(symbol, "attributes", ())

    # Conformance.

    def _provides_requirement(
        self: Any,
        kind: SemanticType,
        name: str,
        method: FunctionSymbol,
        bindings: dict[str, SemanticType] | None = None,
    ) -> bool:
        """Report whether the compiler gives a type the method that a protocol requires."""
        signature = self._substitute_type(method.type, bindings) if bindings else method.type
        if method.is_static:
            if name in JSON_STATIC:
                return self._provides_json(kind, name, method)
            return name in STATIC_METHODS and self._provides_static(kind, name, method)
        if not isinstance(signature, FunctionType):
            return False
        if name == "equals":
            return self._provides_equality(kind, name, signature)
        if name == "compare":
            return self._provides_order(kind, signature)
        if name in ARITHMETIC:
            return self._provides_arithmetic(kind, name, signature)
        if name in {"iter", "reversed", "contains", "get"}:
            return self._provides_iteration(kind, name, signature)
        if signature.parameter_names != ("self",):
            return False
        if name == "to_json":
            return self._provides_json(kind, name, method)
        if name == "clone":
            return self._provides_clone(kind, signature)
        if name == "len":
            return signature.returns == INT64 and is_sized(kind)
        if name == "hash":
            return self._provides_equality(kind, name, signature)
        return name == "to_string" and signature.returns == STRING and self._text_problem(kind) is None

    def _uses_default_text(self: Any, protocol: ProtocolSymbol, name: str, class_symbol: ClassSymbol) -> bool:
        """Report whether the name of a class stands for the `to_string` that `Stringable` asks for."""
        return (
            name == "to_string"
            and STRINGABLE in self._protocol_closure(protocol.type)
            and self._find_method(class_symbol, "to_string") is None
        )

    def _provides_protocol(
        self: Any, protocol: ProtocolSymbol, kind: SemanticType, arguments: tuple[SemanticType, ...] = ()
    ) -> bool:
        """Report whether a built-in type has everything that a protocol requires."""
        bindings = dict(zip(protocol.type_parameters, arguments, strict=False))
        return not protocol.attributes and all(
            self._provides_requirement(kind, name, method, bindings) for name, method in protocol.methods.items()
        )

    def _reject_unboxed_value(self: Any, target: SemanticType, kind: SemanticType, node: ASTNode | None) -> None:
        """Reject a built-in value where a protocol value is needed: only an object carries its methods."""
        if isinstance(base_type(kind), (ClassType, RecordType, TypeParameterType, UnknownType)):
            return
        if isinstance(base_type(kind), ProtocolType) and self._bound_covers(kind, target):
            return
        self._raise_error(
            f"A value of type {kind} cannot become a value of protocol '{target}'",
            node,
            TypeMismatchError,
            code="E0305",
            note=f"{kind} conforms to '{target}' as a bound only: a protocol value holds an object or a record",
            help=f"Take the value with a type parameter: [T: {target}]",
        )


def _names_place(value: ASTNode) -> bool:
    """Tell whether a value of type None is a variable, a field or `None` itself, and not what a call gives."""
    while value.type == ASTType.CLASS_MEMBER_ACCESS and value.children:
        value = value.children[0]
    return value.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.NONE_LITERAL}


def _move(node: ASTNode, kind: ASTType, value: object) -> ASTNode:
    """Make `node` the parent of what it was, in place, since the tree around it keeps the node."""
    inner = ASTNode(type=node.type, value=node.value, children=node.children, token=node.token, metadata=node.metadata)
    node.type, node.value, node.children, node.metadata = kind, value, [inner], {}
    return inner
