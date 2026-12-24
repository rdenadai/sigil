"""What verification reads of an analyzed program: types, constants, and the functions that it can follow."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from src.analyzer.contracts.loops import has_measure
from src.analyzer.contracts.names import checked_name, ends_with_caller, is_kept, is_made
from src.analyzer.symbols import FunctionSymbol, RecordSymbol, substitute_type
from src.analyzer.expressions.text import text_parts
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    CollectionType,
    EnumType,
    GenericType,
    OptionType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    is_printable,
)
from src.module_graph import STD_MODULE_ROOT, ModuleGraph
from src.parser.decorators import VERIFY_STRICT
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType


# Code that ends when the functions that it calls end. A `loop` needs a `decreases` besides, which stops the program
# when it does not hold.
_ENDS = {
    ASTType.FUNCTION_DECLARATION,
    ASTType.VARIABLE_DECLARATION,
    ASTType.CONSTANT_DECLARATION,
    ASTType.RETURN_STATEMENT,
    ASTType.ASSERT_STATEMENT,
    ASTType.CONDITIONAL_STATEMENT,
    ASTType.FOR_STATEMENT,
    ASTType.LOOP_STATEMENT,
    ASTType.RANGE_EXPRESSION,
    ASTType.BREAK_STATEMENT,
    ASTType.CONTINUE_STATEMENT,
    ASTType.IF_STATEMENT,
    ASTType.ELSE_IF_STATEMENT,
    ASTType.ELSE_STATEMENT,
    ASTType.INTEGER_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.STRING_TEMPLATE,
    ASTType.IDENTIFIER,
    ASTType.UNARY_EXPRESSION,
    ASTType.BINARY_EXPRESSION,
    ASTType.LOGICAL_EXPRESSION,
    ASTType.CHAINED_COMPARISON_EXPRESSION,
    ASTType.TERNARY_EXPRESSION,
    ASTType.CAST_EXPRESSION,
    ASTType.ASSIGNMENT_EXPRESSION,
    ASTType.CALL_EXPRESSION,
    ASTType.CLASS_MEMBER_ACCESS,
    ASTType.NONE_LITERAL,
    ASTType.RECORD_LITERAL,
    ASTType.NAMED_ARGUMENT,
    ASTType.COALESCE_EXPRESSION,
    ASTType.TYPE_TEST,
    ASTType.MATCH_EXPRESSION,
    ASTType.MATCH_ARM,
    ASTType.MAP_ENTRY,
    ASTType.WILDCARD_PATTERN,
    ASTType.IDENTIFIER_PATTERN,
    ASTType.TYPE_PATTERN,
    ASTType.BINDING_PATTERN,
    ASTType.OR_PATTERN,
    ASTType.RESULT_PATTERN,
    ASTType.RANGE_PATTERN,
    ASTType.STRUCT_PATTERN,
    ASTType.REST_PATTERN,
    ASTType.TUPLE_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.ARRAY_LITERAL,
    ASTType.TUPLE_PATTERN,
    ASTType.SPREAD_EXPRESSION,
    ASTType.DESTRUCTURING_DECLARATION,
    ASTType.DESTRUCTURING_ASSIGNMENT,
}

# The methods of a list or a string that verification follows.
_LIST_METHODS = {f"{kind}.{name}" for kind in ("list", "array") for name in ("get", "set", "contains", "append", "len")}
_LIST_METHODS |= {"collection.len", "string.len"}

_CONSTANTS = {NONE, BOOL, BYTE, CHAR, STRING, INT8, INT32, INT64, FLOAT32, FLOAT64}

Cases = list[tuple[str, dict[str, SemanticType]]]


# A function by its module and its name.
Source = tuple[str, str]


class NotModelled(Exception):
    """The program uses something that has no exact translation, so nothing is said about the function."""

    def __init__(self, reason: str, node: ASTNode | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.node = node
        # What the calls of lemmas before this place need a complete proof of.
        self.rests: frozenset[Source] = frozenset()


@dataclass(frozen=True, slots=True)
class Subject:
    """A function to verify. Without a symbol verification does not follow it; code outside functions has no name."""

    name: str
    node: ASTNode
    symbol: FunctionSymbol | None
    reason: str = ""


# The expression before the dot, when it is not a name.
RECEIVER = "junction_receiver_expression"


def is_product(kind: SemanticType) -> bool:
    """Whether a value has fields and only one case: a record, or a tuple with a fixed length."""
    if isinstance(kind, TupleType):
        return not kind.variadic
    return isinstance(kind.base if isinstance(kind, GenericType) else kind, RecordType)


def is_list(kind: SemanticType) -> bool:
    """Whether a value has a length and elements that can change: a list or an array."""
    return isinstance(kind, ArrayType) or isinstance(kind, CollectionType) and kind.name.startswith("list[")


def element_of(kind: SemanticType) -> SemanticType:
    """The type of the elements of a list or an array."""
    assert isinstance(kind, CollectionType | ArrayType)
    return kind.element


def nodes_of(root: ASTNode) -> Iterator[ASTNode]:
    """Every node of a body, with the conditions that a branch keeps in its value."""
    pending = [root]
    while pending:
        node = pending.pop()
        yield node
        pending.extend(node.children)
        if isinstance(node.value, ASTNode):
            pending.append(node.value)
        if RECEIVER in node.metadata:
            pending.append(node.metadata[RECEIVER])


def contract_code(declaration: ASTNode) -> list[ASTNode]:
    """The statements of a function with a contract: its checks around a call of its body.

    With a `decreases` most of them are in another function, which has the same parameters.
    """
    *before, last = declaration.children or [declaration]
    call = last.children[0] if last.type == ASTType.RETURN_STATEMENT and last.children else last
    if call.type != ASTType.CALL_EXPRESSION or not is_kept(str(call.value)):
        return declaration.children
    symbol: Any = call.metadata["resolved_symbol"]
    return [*before, *symbol.declaration.children]


class Program:
    def __init__(
        self, graph: ModuleGraph, analyses: dict[str, Any], dependencies: frozenset[str] = frozenset()
    ) -> None:
        self._analyses = analyses
        self._modules = [
            name
            for name, unit in graph.modules.items()
            if STD_MODULE_ROOT not in unit.path.parents and name.split(".")[0] not in dependencies
        ]
        # The module of each function at the top of a file that no decorator replaces.
        self._owners: dict[int, str] = {}
        for name in graph.modules:
            for node in map(_exported, analyses[name]["body"]):
                if node.type == ASTType.FUNCTION_DECLARATION:
                    self._owners[id(node)] = name
                elif node.type == ASTType.TEST_DECLARATION:
                    self._owners[id(node.children[0])] = name
                elif node.type == ASTType.RECORD_DECLARATION:
                    self._owners[id(node)] = name
        self._records: dict[str, RecordSymbol] = (
            next(iter(analyses.values()))["module_record_symbols"] if analyses else {}
        )
        self._cases: dict[SemanticType, Cases] = {}
        self._endless: dict[int, bool] = {}
        self._recursive: dict[int, bool] = {}

    def types(self, declaration: ASTNode) -> dict[int, SemanticType]:
        return self.analysis(declaration)["node_types"]

    def analysis(self, declaration: ASTNode) -> dict[str, Any]:
        """The analysis of the module of a function."""
        return self._analyses[self._owners[id(declaration)]]

    def source_of(self, declaration: ASTNode) -> Source:
        """The function of the source that a function belongs to: a made one does the work of another."""
        return self._owners[id(declaration)], checked_name(declaration.value.name)

    def record(self, kind: SemanticType) -> RecordSymbol | None:
        """The symbol of a record type."""
        base = kind.base if isinstance(kind, GenericType) else kind
        return self._records.get(base.name) if isinstance(base, RecordType) else None

    def cases(self, kind: SemanticType) -> Cases:
        """The cases of a type, each with the types of its fields. A record or a tuple has one."""
        if kind not in self._cases:
            self._cases[kind] = self._find_cases(kind)
        return self._cases[kind]

    def runs_no_method(self, kind: SemanticType | None, seen: frozenset[SemanticType] = frozenset()) -> bool:
        """Whether a comparison or the text of such a value runs no code of the program, as `equals` of a class does."""
        if kind is None:
            return False
        kind = kind.wide or kind
        if kind == NONE or kind in seen or is_printable(kind):
            return True
        seen |= {kind}
        if isinstance(kind, EnumType) or self.record(kind) is not None:
            return all(self.runs_no_method(part, seen) for _, fields in self.cases(kind) for part in fields.values())
        inner = text_parts(kind)
        return inner is not None and all(self.runs_no_method(part, seen) for part in inner)

    def never_changes(self, kind: SemanticType, seen: frozenset[SemanticType] = frozenset()) -> bool:
        """Whether no code can change a value of a type, nor anything that it leads to."""
        kind = kind.wide or kind
        if kind in seen or kind in _CONSTANTS:
            return True
        if not isinstance(kind, OptionType | ResultType | EnumType | TupleType) and self.record(kind) is None:
            return False
        parts = [part for _, fields in self.cases(kind) for part in fields.values()]
        return all(self.never_changes(part, seen | {kind}) for part in parts)

    def _find_cases(self, kind: SemanticType) -> Cases:
        if isinstance(kind, OptionType):
            return [("None", {}), ("", {"": kind.inner})]
        if isinstance(kind, ResultType):
            return [("Ok", {"": kind.success}), ("Err", {"": kind.error})]
        if isinstance(kind, TupleType):
            return [("", {str(index): part for index, part in enumerate(kind.elements)})]
        if isinstance(kind, EnumType):
            return [(name, kind.fields(name)) for name in kind.variants()]
        record = self.record(kind)
        if record is None:
            raise NotModelled(f"a value of type {kind}")
        arguments = kind.arguments if isinstance(kind, GenericType) else ()
        bindings = dict(zip(record.type_parameters, arguments, strict=True))
        return [("", {name: substitute_type(field.type, bindings) for name, field in record.fields.items()})]

    def main_types(self, module: str) -> dict[int, SemanticType]:
        return self._analyses[module]["node_types"]

    def follows(self, symbol: object) -> bool:
        """Whether a call of this symbol runs the statements of its declaration, and nothing else."""
        return isinstance(symbol, FunctionSymbol) and id(symbol.declaration) in self._owners

    def verifies(self, declaration: ASTNode) -> bool:
        """Whether a function is one of the program itself, not of a package or of `std`."""
        return self._owners[id(declaration)] in self._modules

    def subjects(self) -> Iterator[tuple[str, Subject]]:
        """The functions that are declared pure, have a contract, or have to keep one of another function."""
        for module in self._modules:
            symbols = self._analyses[module]["symbols"]
            for item in self._analyses[module]["body"]:
                node = _exported(item)
                if node.type == ASTType.FUNCTION_DECLARATION:
                    if not is_made(node.value.name) and _has_obligation(node):
                        yield module, self._function(node, symbols.get(node.value.name))
                elif node.type == ASTType.TEST_DECLARATION:
                    continue  # It runs in no build, and `tests` gives those that `sigil test` can use.
                elif node.type == ASTType.MAIN_DECLARATION and _has_obligation(node):
                    yield module, Subject("main", node, None)
                elif node.type == ASTType.DECORATOR:
                    inner = next(iter(node.children), node)
                    while inner.type == ASTType.DECORATOR and inner.children:
                        inner = inner.children[0]
                    if inner.type == ASTType.FUNCTION_DECLARATION and _has_obligation(inner):
                        yield module, Subject(inner.value.name, inner, None, "a decorator replaces it")
                elif node.type == ASTType.CLASS_DECLARATION:
                    for member in node.children:
                        if member.type == ASTType.CLASS_METHOD and not is_made(member.value.fn.name):
                            if _has_obligation(member):
                                name = f"{node.value}.{member.value.fn.name}"
                                yield module, Subject(name, member, None, "it is a method")
                        elif _has_obligation(member):
                            yield module, Subject("", member, None)
                elif _has_obligation(node):
                    yield module, Subject("", node, None)

    def tests(self, module: str) -> Iterator[tuple[int, Subject]]:
        """The tests that get all their arguments from the builtin generators, by their index in the file."""
        body = self._analyses[module]["body"]
        tests = [node for node in body if node.type == ASTType.TEST_DECLARATION]
        for index, node in enumerate(tests):
            function, *generators = node.children
            if function.value.params and not generators:
                yield index, self._function(function, self._analyses[module]["symbols"].get(function.value.name))

    @staticmethod
    def _function(node: ASTNode, symbol: Any) -> Subject:
        function = node.value
        reason = ""
        if function.type_parameters:
            reason = "it is generic"
        elif function.is_async:
            reason = "it is async"
        elif not isinstance(symbol, FunctionSymbol):
            reason = "it is not a function that can be called by its name"
        return Subject(function.name, node, None if reason else symbol, reason)

    def may_not_end(self, declaration: ASTNode) -> bool:
        """Whether a function calls itself in some way, or has anything that is not known to end."""
        return self._reaches_loop(declaration, [])

    def calls_itself(self, declaration: ASTNode) -> bool:
        if id(declaration) not in self._recursive:
            self._recursive[id(declaration)] = self._reaches(declaration, declaration)
        return self._recursive[id(declaration)]

    def _reaches(self, start: ASTNode, wanted: ASTNode) -> bool:
        pending, seen = [start], {id(start)}
        while pending:
            for callee in self._callees(pending.pop()):
                if callee is wanted:
                    return True
                if id(callee) not in seen:
                    seen.add(id(callee))
                    pending.append(callee)
        return False

    def _callees(self, declaration: ASTNode) -> Iterator[ASTNode]:
        for node in nodes_of(declaration):
            symbol: Any = node.metadata.get("resolved_symbol")
            if node.type == ASTType.CALL_EXPRESSION and self.follows(symbol):
                yield symbol.declaration

    def _ends_as_member(self, node: ASTNode) -> bool:
        """Whether a call is a method of a list, or `clone`, that runs no code of the program."""
        kind = node.metadata.get("provided_method") or node.metadata.get("builtin_receiver")
        if node.metadata.get("builtin_member") in _LIST_METHODS:
            return node.value != "contains" or isinstance(kind, SemanticType) and self.runs_no_method(kind)
        return node.value == "clone" and isinstance(kind, SemanticType) and self.runs_no_method(kind)

    def _runs_method(self, node: ASTNode, types: dict[int, SemanticType]) -> bool:
        """Whether a comparison, a template or a builtin function calls a method of a class, which no node shows."""
        if node.type == ASTType.CALL_EXPRESSION:
            if not getattr(node.metadata.get("resolved_symbol"), "is_builtin", False):
                return False
        elif node.type not in {
            ASTType.LOGICAL_EXPRESSION,
            ASTType.CHAINED_COMPARISON_EXPRESSION,
            ASTType.STRING_TEMPLATE,
        }:
            return False
        return any(
            child.type != ASTType.NONE_LITERAL and not self.runs_no_method(types.get(id(child)))
            for child in node.children
        )

    def _may_grow(self, declaration: ASTNode, loop: ASTNode, types: dict[int, SemanticType]) -> bool:
        """Whether a loop over a list can make that list longer, so that it does not end."""
        source = loop.children[len(loop.value)]
        kind = types.get(id(source))
        if not isinstance(kind, CollectionType):
            return False
        names = {parameter.name for parameter in declaration.value.params}
        if declaration.value.is_pure and source.type == ASTType.IDENTIFIER and source.value in names:
            return False
        return any(
            node.metadata.get("builtin_member") == "list.append"
            or self.follows(symbol := node.metadata.get("resolved_symbol"))
            and not symbol.declaration.value.is_pure  # type: ignore[union-attr]
            for node in nodes_of(loop)
            if node.type == ASTType.CALL_EXPRESSION
        )

    def _reaches_loop(self, declaration: ASTNode, open_calls: list[ASTNode]) -> bool:
        """`open_calls` are the functions on the way here, and the last one calls this one."""
        known = self._endless.get(id(declaration))
        if known is not None:
            return known
        for index, item in enumerate(open_calls):
            if declaration is item:
                # A recursion ends when each call of it passes a value on that gets smaller.
                around = [*open_calls[index + 1 :], declaration]
                return not all(ends_with_caller(call.value.name) for call in around)
        types = self.types(declaration)
        result = any(
            node.type not in _ENDS
            or node.type == ASTType.LOOP_STATEMENT
            and not has_measure(node)
            or node.type == ASTType.FOR_STATEMENT
            and self._may_grow(declaration, node, types)
            or node.type == ASTType.CALL_EXPRESSION
            and not getattr(node.metadata.get("resolved_symbol"), "is_builtin", False)
            and not self.follows(node.metadata.get("resolved_symbol"))
            and not self._ends_as_member(node)
            or self._runs_method(node, types)
            for node in nodes_of(declaration)
        ) or any(
            self._reaches_loop(callee, [*open_calls, declaration])
            for callee in self._callees(declaration)
            # No call of a lemma runs, but a proof of the lemma that rests on this function would go round in a circle.
            if not callee.value.is_lemma or declaration.value.is_lemma or self._reaches(callee, declaration)
        )
        if result or not open_calls:
            self._endless[id(declaration)] = result
        return result


def _exported(node: ASTNode) -> ASTNode:
    return node.children[0] if node.type == ASTType.EXPORT_DECLARATION and node.children else node


def _has_obligation(node: ASTNode) -> bool:
    if VERIFY_STRICT in node.metadata:
        return True
    function = node.value.fn if node.type == ASTType.CLASS_METHOD else node.value
    if isinstance(function, ASTFunctionDeclaration) and function.is_pure:
        return True
    return any(
        "contract" in item.metadata
        or "contract_call" in item.metadata
        or item.type == ASTType.CALL_EXPRESSION
        and is_kept(str(item.value))
        for item in nodes_of(node)
    )


__all__ = [
    "RECEIVER",
    "Cases",
    "NotModelled",
    "Program",
    "Source",
    "Subject",
    "contract_code",
    "element_of",
    "is_list",
    "is_product",
    "nodes_of",
]
