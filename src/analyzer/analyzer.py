"""Public semantic analyzer facade."""

from __future__ import annotations

from typing import Any

from src.analyzer.base import AnalyzerBase
from src.analyzer.collections import CollectionAnalyzerMixin
from src.analyzer.patterns import PatternAnalyzerMixin
from src.analyzer.records import RecordAnalyzerMixin
from src.analyzer.expressions import ExpressionAnalyzerMixin
from src.analyzer.generics import GenericAnalyzerMixin
from src.analyzer.statements import StatementAnalyzerMixin
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, RecordSymbol
from src.analyzer.types import (
    CALLABLE,
    ArrayType,
    CollectionType,
    INT32,
    INT64,
    NONE,
    STRING,
    ClassType,
    FunctionType,
    GenericType,
    ProtocolType,
    RecordType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
)
from src.parser.schema import ASTType


class SemanticAnalyzer(
    CollectionAnalyzerMixin,
    RecordAnalyzerMixin,
    PatternAnalyzerMixin,
    GenericAnalyzerMixin,
    ExpressionAnalyzerMixin,
    StatementAnalyzerMixin,
    AnalyzerBase,
):
    """Analyze a parsed AST and return a mapping-compatible result."""

    def __init__(self, ast: dict[str, Any]):
        super().__init__(ast)

    def _register_builtins(self) -> None:
        stringable = ProtocolSymbol("Stringable", ProtocolType("Stringable"))
        stringable.methods["to_string"] = FunctionSymbol(
            "to_string",
            FunctionType("to_string", parameters=(TypeParameterType("Self"),), returns=STRING),
        )
        self.current_scope.define("Stringable", stringable)
        self.current_scope.define(
            "print",
            FunctionSymbol("print", FunctionType("print", parameters=(CALLABLE,), returns=NONE), is_builtin=True),
        )
        self.current_scope.define(
            "input",
            FunctionSymbol("input", FunctionType("input", parameters=(), returns=STRING), is_builtin=True),
        )
        self.current_scope.define(
            "range",
            FunctionSymbol("range", FunctionType("range", parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True),
        )
        self.current_scope.define(
            "iter",
            FunctionSymbol("iter", FunctionType("iter", parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True),
        )
        self.current_scope.define(
            "next",
            FunctionSymbol("next", FunctionType("next", parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True),
        )
        for name in ("take", "skip", "transform", "filter", "to_list", "reduce", "each"):
            parameters = (
                (CALLABLE, INT64)
                if name in {"take", "skip"}
                else (CALLABLE, CALLABLE)
                if name in {"transform", "filter"}
                else (CALLABLE,)
                if name == "to_list"
                else (CALLABLE, CALLABLE, CALLABLE)
                if name == "reduce"
                else (CALLABLE, CALLABLE)
            )
            self.current_scope.define(
                name,
                FunctionSymbol(name, FunctionType(name, parameters=parameters, returns=CALLABLE), is_builtin=True),
            )
        self.current_scope.define(
            "Ok",
            FunctionSymbol("Ok", FunctionType("Ok", parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True),
        )
        self.current_scope.define(
            "Err",
            FunctionSymbol("Err", FunctionType("Err", parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True),
        )
        self.current_scope.define(
            "len",
            FunctionSymbol("len", FunctionType("len", parameters=(CALLABLE,), returns=INT32), is_builtin=True),
        )
        self.current_scope.define(
            "abs",
            FunctionSymbol("abs", FunctionType("abs", parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True),
        )
        self.current_scope.define(
            "min",
            FunctionSymbol(
                "min", FunctionType("min", parameters=(CALLABLE, CALLABLE), returns=CALLABLE), is_builtin=True
            ),
        )
        self.current_scope.define(
            "max",
            FunctionSymbol(
                "max", FunctionType("max", parameters=(CALLABLE, CALLABLE), returns=CALLABLE), is_builtin=True
            ),
        )

    def _predeclare_functions(self) -> None:
        """Register top-level function signatures before analysis."""
        for node in self._ast.get("body", []):
            if node.type not in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}:
                continue
            name = node.value.name
            if self.current_scope.contains_local(name):
                existing = self.current_scope.lookup(name)
                if not (isinstance(existing, FunctionSymbol) and existing.is_builtin):
                    self._raise_error(f"Function '{name}' already declared", node)
            type_parameters = self._type_parameter_names(node.value.type_parameters, node)
            self._push_type_parameters(type_parameters)
            params = tuple(
                self._type_from_ast(param.declared_type)
                if param.declared_type is not None
                else self._annotation_type(param.value, param.type_name)
                for param in node.value.params
            )
            returns = (
                self._type_from_ast(node.value.return_type_node)
                if node.value.return_type_node is not None
                else self._annotation_type(node.value.return_type, node.value.return_type_name)
            )
            self._pop_type_parameters()
            if node.type == ASTType.MAIN_DECLARATION:
                returns = INT32
            self.current_scope.define(
                name,
                FunctionSymbol(
                    name,
                    FunctionType(
                        name,
                        params,
                        returns,
                        tuple(param.name for param in node.value.params),
                        tuple(param.default for param in node.value.params),
                    ),
                    node,
                    type_parameters=type_parameters,
                    type_parameter_bounds=node.value.type_parameter_bounds,
                ),
            )
        for node in self._ast.get("body", []):
            if node.type in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}:
                symbol = self.current_scope.lookup(node.value.name)
                assert isinstance(symbol, FunctionSymbol)
                self._validate_type_parameter_bound_names(symbol, node)

    def _predeclare_classes(self) -> None:
        for node in self._ast.get("body", []):
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            if self.current_scope.contains_local(node.value):
                self._raise_error(f"Class '{node.value}' already declared", node)
            type_parameters = self._type_parameter_names(node.metadata.get("type_parameters", ()), node)
            bases = tuple(node.metadata.get("bases", ()))
            self.current_scope.define(
                node.value,
                ClassSymbol(
                    node.value,
                    ClassType(node.value, bases),
                    bases=bases,
                    type_parameters=type_parameters,
                    type_parameter_bounds=node.metadata.get("type_parameter_bounds", ()),
                    is_abstract=bool(node.metadata.get("is_abstract", False)),
                ),
            )
        for node in self._ast.get("body", []):
            if node.type == ASTType.CLASS_DECLARATION:
                symbol = self.current_scope.lookup(node.value)
                assert isinstance(symbol, ClassSymbol)
                self._validate_type_parameter_bound_names(symbol, node)
        self._resolve_class_bases()
        self._validate_class_mro()

    def _predeclare_records(self) -> None:
        for node in self._ast.get("body", []):
            if node.type != ASTType.RECORD_DECLARATION:
                continue
            if self.current_scope.contains_local(node.value):
                self._raise_error(f"Record '{node.value}' already declared", node)
            type_parameters = self._type_parameter_names(node.metadata.get("type_parameters", ()), node)
            self.current_scope.define(
                node.value,
                RecordSymbol(
                    node.value,
                    RecordType(node.value),
                    type_parameters=type_parameters,
                    type_parameter_bounds=node.metadata.get("type_parameter_bounds", ()),
                ),
            )
        for node in self._ast.get("body", []):
            if node.type == ASTType.RECORD_DECLARATION:
                symbol = self.current_scope.lookup(node.value)
                assert isinstance(symbol, RecordSymbol)
                self._validate_type_parameter_bound_names(symbol, node)

    def _predeclare_protocols(self) -> None:
        for node in self._ast.get("body", []):
            if node.type != ASTType.PROTOCOL_DECLARATION:
                continue
            name = node.value.name
            if self.current_scope.contains_local(name):
                self._raise_error(f"Protocol '{name}' already declared", node)
            type_parameters = self._type_parameter_names(node.value.type_parameters, node)
            associated_types = tuple(
                member.value.name for member in node.children if member.type == ASTType.PROTOCOL_ASSOCIATED_TYPE
            )
            if len(set(associated_types)) != len(associated_types):
                duplicate = next(
                    name for index, name in enumerate(associated_types) if name in associated_types[:index]
                )
                self._raise_error(f"Duplicate associated type '{duplicate}'", node)
            self.current_scope.define(
                name,
                ProtocolSymbol(
                    name,
                    ProtocolType(name, type_parameters),
                    type_parameters=type_parameters,
                    type_parameter_bounds=node.value.type_parameter_bounds,
                    associated_types=associated_types,
                ),
            )
        for node in self._ast.get("body", []):
            if node.type == ASTType.PROTOCOL_DECLARATION:
                symbol = self.current_scope.lookup(node.value.name)
                assert isinstance(symbol, ProtocolSymbol)
                self._validate_type_parameter_bound_names(symbol, node)

    def _resolve_class_bases(self) -> None:
        classes = {
            name: symbol for name, symbol in self.current_scope.symbols.items() if isinstance(symbol, ClassSymbol)
        }
        nodes = {node.value: node for node in self._ast.get("body", []) if node.type == ASTType.CLASS_DECLARATION}
        for name, symbol in classes.items():
            node = nodes[name]
            self._push_type_parameters(symbol.type_parameters)
            self._forwarded_type_parameter_bounds = dict(
                zip(symbol.type_parameters, symbol.type_parameter_bounds, strict=True)
            )
            try:
                base_types: list[SemanticType] = []
                substitutions: list[dict[str, SemanticType]] = []
                for base_node in node.metadata.get("base_type_arguments", ()):
                    base_name = str(base_node.value)
                    base_symbol = classes.get(base_name)
                    if base_symbol is None:
                        self._raise_error(f"Unknown base class '{base_name}'", node)
                    assert base_symbol is not None
                    arguments = (
                        tuple(self._type_from_ast(argument) for argument in base_node.children)
                        if base_node.type == ASTType.GENERIC_TYPE
                        else ()
                    )
                    expected = len(base_symbol.type_parameters)
                    if arguments and not expected:
                        self._raise_error(f"'{base_name}' is not a generic base", base_node)
                    if len(arguments) != expected:
                        self._raise_error(
                            f"Generic base '{base_name}' expects {expected} argument(s), got {len(arguments)}",
                            base_node,
                        )
                    for argument, argument_node in zip(arguments, base_node.children, strict=True):
                        if argument.name == "Unknown" and argument_node.type == ASTType.IDENTIFIER:
                            self._raise_error(f"Unknown type '{argument_node.value}'", argument_node)
                    self._validate_type_parameter_bounds(
                        base_symbol,
                        dict(zip(base_symbol.type_parameters, arguments, strict=True)),
                        base_node,
                    )
                    base_types.append(GenericType(base_symbol.type, arguments) if arguments else base_symbol.type)
                    substitutions.append(dict(zip(base_symbol.type_parameters, arguments, strict=True)))
                symbol.base_types = tuple(base_types)
                symbol.base_substitutions = tuple(substitutions)
            finally:
                self._forwarded_type_parameter_bounds = {}
                self._pop_type_parameters()

    def _validate_class_mro(self) -> None:
        classes = {
            name: symbol for name, symbol in self.current_scope.symbols.items() if isinstance(symbol, ClassSymbol)
        }
        nodes = {node.value: node for node in self._ast.get("body", []) if node.type == ASTType.CLASS_DECLARATION}
        resolving: set[str] = set()

        def linearize(name: str) -> tuple[str, ...]:
            symbol = classes[name]
            if symbol.mro:
                return symbol.mro
            if name in resolving:
                self._raise_error(f"Inheritance cycle involving '{name}'", nodes[name])
            resolving.add(name)
            parent_mros: list[list[str]] = []
            for base in symbol.bases:
                if base not in classes:
                    self._raise_error(f"Unknown base class '{base}'", nodes[name])
                parent_mros.append(list(linearize(base)))
            parent_mros.append(list(symbol.bases))
            result = [name]
            while any(parent_mros):
                candidate = next(
                    (
                        item
                        for sequence in parent_mros
                        if sequence
                        for item in [sequence[0]]
                        if all(item not in other[1:] for other in parent_mros)
                    ),
                    None,
                )
                if candidate is None:
                    self._raise_error(f"Inconsistent method resolution order for '{name}'", nodes[name])
                assert candidate is not None
                result.append(candidate)
                for sequence in parent_mros:
                    if sequence and sequence[0] == candidate:
                        sequence.pop(0)
            resolving.remove(name)
            symbol.mro = tuple(result)
            return symbol.mro

        for name in classes:
            linearize(name)

    def analyze(self):
        self._register_builtins()
        self._predeclare_protocols()
        self._predeclare_records()
        self._predeclare_classes()
        self._predeclare_compile_time_values()
        self._predeclare_functions()
        result = super().analyze()
        self._validate_record_cycles()
        for node in self._ast.get("body", []):
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            class_symbol = self.current_scope.lookup(node.value)
            if isinstance(class_symbol, ClassSymbol):
                self._record_implicit_protocol_implementations(node, class_symbol)
        self._validate_abstract_classes()
        return result

    def _validate_record_cycles(self) -> None:
        records = {
            name: symbol for name, symbol in self.current_scope.symbols.items() if isinstance(symbol, RecordSymbol)
        }
        nodes = {node.value: node for node in self._ast.get("body", []) if node.type == ASTType.RECORD_DECLARATION}

        def record_edges(semantic_type: SemanticType) -> tuple[str, ...]:
            if isinstance(semantic_type, RecordType):
                return (semantic_type.name,)
            if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType):
                return (
                    semantic_type.base.name,
                    *tuple(edge for argument in semantic_type.arguments for edge in record_edges(argument)),
                )
            if isinstance(
                semantic_type, (ArrayType, CollectionType, OptionType, ResultType, MapType, TupleType, UnionType)
            ):
                values: list[SemanticType] = []
                for attribute in ("element", "inner", "success", "error", "key", "value", "elements"):
                    nested = getattr(semantic_type, attribute, None)
                    if attribute == "elements" and isinstance(semantic_type, UnionType):
                        nested = semantic_type.members
                    values.extend(nested if isinstance(nested, tuple) else (nested,) if nested is not None else ())
                return tuple(edge for value in values for edge in record_edges(value))
            return ()

        def visit(name: str, path: tuple[str, ...]) -> None:
            if name in path:
                self._raise_error(f"Recursive record field involving '{name}'", nodes[name])
            symbol = records.get(name)
            if symbol is None:
                return
            for field in symbol.fields.values():
                for child in record_edges(field.type):
                    visit(child, (*path, name))

        for name in records:
            visit(name, ())

    def _validate_abstract_classes(self) -> None:
        """Reject concrete classes that retain abstract methods."""
        nodes = {node.value: node for node in self._ast.get("body", []) if node.type == ASTType.CLASS_DECLARATION}
        for name, symbol in self.current_scope.symbols.items():
            if not isinstance(symbol, ClassSymbol) or symbol.is_abstract:
                continue
            abstract_methods: dict[str, FunctionSymbol] = {}
            for owner_name in reversed(symbol.mro or (name,)):
                owner = self.current_scope.lookup(owner_name)
                if not isinstance(owner, ClassSymbol):
                    continue
                for method_name, method in owner.methods.items():
                    if method.is_abstract:
                        abstract_methods[method_name] = method
                    else:
                        abstract_methods.pop(method_name, None)
            if abstract_methods:
                missing = next(iter(abstract_methods))
                self._raise_error(
                    f"Concrete class '{name}' does not implement abstract method '{missing}'",
                    nodes.get(name),
                )

    def _predeclare_compile_time_values(self) -> None:
        """Snapshot top-level integer bindings before function signatures resolve."""
        for node in self._ast.get("body", []):
            if node.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} or not node.children:
                continue
            value = self._constant_integer(node.children[0])
            if value is not None:
                self._top_level_compile_time_values[node.value.name] = value


__all__ = ["SemanticAnalyzer"]
