"""Public semantic analyzer facade."""

from __future__ import annotations

from itertools import chain
from typing import Any

from src.analyzer.base import AnalyzerBase
from src.analyzer.classes import (
    ConstructorAnalyzerMixin,
    DeriveAnalyzerMixin,
    ReceiverCaptureAnalyzerMixin,
    StaticFieldAnalyzerMixin,
    hoist_static_fields,
)
from src.analyzer.collections import CollectionAnalyzerMixin
from src.analyzer.conversions import ConversionAnalyzerMixin
from src.analyzer.decorators import DecoratorAnalyzerMixin
from src.analyzer.patterns import PatternAnalyzerMixin
from src.analyzer.records import RecordAnalyzerMixin
from src.analyzer.expressions import ExpressionAnalyzerMixin
from src.analyzer.effects import EffectsAnalyzerMixin
from src.analyzer.ffi import ForeignFunctionAnalyzerMixin
from src.analyzer.generators import GeneratorAnalyzerMixin
from src.analyzer.generics import GenericAnalyzerMixin
from src.analyzer.junctions import JunctionAnalyzerMixin
from src.analyzer.ownership import OwnershipAnalyzerMixin
from src.analyzer.purity.requests import PurityRequestMixin
from src.analyzer.schema import SemanticError
from src.analyzer.statements import StatementAnalyzerMixin
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    HandleSymbol,
    ModuleSymbol,
    NumericLiteralSymbol,
    ProtocolSymbol,
    RecordSymbol,
    VariableSymbol,
    linkable_codegen_name,
    persistent_arguments,
    qualified_codegen_name,
)
from src.analyzer.types import (
    CALLABLE,
    ArrayType,
    CollectionType,
    INT32,
    INT64,
    NONE,
    ClassType,
    FunctionType,
    GenericType,
    IteratorType,
    ProtocolType,
    CRecordType,
    RecordType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    UnknownType,
    UnionType,
)
from src.analyzer.type_parts import too_deep_to_specialize
from src.parser.schema import ASTNode, ASTType
from src.analyzer.comptime import ComptimeAnalyzerMixin
from src.analyzer.core_protocols import CoreProtocolMixin
from src.analyzer.contracts import (
    ContractLoweringMixin,
    LemmaAnalyzerMixin,
    LoopContractMixin,
    RecursionContractMixin,
)
from src.analyzer.refinements.analysis import RefinementAnalyzerMixin
from src.analyzer.enums import (
    EnumAnalyzerMixin,
    EnumPatternAnalyzerMixin,
    EqualityAnalyzerMixin,
    hoist_variants,
)
from src.analyzer.destructuring import DestructuringAnalyzerMixin
from src.analyzer.tasks import TASK_BUILTINS, TaskAnalyzerMixin
from src.analyzer.literal_contexts import LiteralContextAnalyzerMixin
from src.analyzer.matrix.calls import MatrixCallAnalyzerMixin
from src.analyzer.matrix.literals import MatrixLiteralAnalyzerMixin
from src.analyzer.matrix.methods import MatrixTargetAnalyzerMixin
from src.analyzer.matrix.operators import MatrixOperatorAnalyzerMixin
from src.analyzer.open_literals import OpenLiteralAnalyzerMixin
from src.analyzer.present_values import PresentValueAnalyzerMixin
from src.analyzer.testing import TestingAnalyzerMixin
from src.analyzer.unions import UnionAnalyzerMixin
from src.analyzer.workers import WorkerAnalyzerMixin

DEFINITIONS = {
    ASTType.FUNCTION_DECLARATION,
    ASTType.EXTERN_DECLARATION,
    ASTType.MAIN_DECLARATION,
    ASTType.CLASS_DECLARATION,
    ASTType.RECORD_DECLARATION,
    ASTType.ENUM_DECLARATION,
    ASTType.PROTOCOL_DECLARATION,
    ASTType.EFFECT_DECLARATION,
}
CALLS = {
    ASTType.CALL_EXPRESSION,
    ASTType.CLASS_MEMBER_ACCESS,
    ASTType.SAFE_MEMBER_EXPRESSION,
    ASTType.PIPE_EXPRESSION,
}


class SemanticAnalyzer(
    PurityRequestMixin,
    ContractLoweringMixin,
    LemmaAnalyzerMixin,
    LoopContractMixin,
    RecursionContractMixin,
    RefinementAnalyzerMixin,
    CoreProtocolMixin,
    GeneratorAnalyzerMixin,
    TestingAnalyzerMixin,
    WorkerAnalyzerMixin,
    ComptimeAnalyzerMixin,
    TaskAnalyzerMixin,
    EqualityAnalyzerMixin,
    EnumPatternAnalyzerMixin,
    UnionAnalyzerMixin,
    LiteralContextAnalyzerMixin,
    OpenLiteralAnalyzerMixin,
    MatrixLiteralAnalyzerMixin,
    MatrixCallAnalyzerMixin,
    MatrixTargetAnalyzerMixin,
    MatrixOperatorAnalyzerMixin,
    OwnershipAnalyzerMixin,
    PresentValueAnalyzerMixin,
    DestructuringAnalyzerMixin,
    JunctionAnalyzerMixin,
    EffectsAnalyzerMixin,
    ForeignFunctionAnalyzerMixin,
    DecoratorAnalyzerMixin,
    CollectionAnalyzerMixin,
    ConversionAnalyzerMixin,
    EnumAnalyzerMixin,
    RecordAnalyzerMixin,
    PatternAnalyzerMixin,
    GenericAnalyzerMixin,
    ReceiverCaptureAnalyzerMixin,
    StaticFieldAnalyzerMixin,
    ConstructorAnalyzerMixin,
    DeriveAnalyzerMixin,
    ExpressionAnalyzerMixin,
    StatementAnalyzerMixin,
    AnalyzerBase,
):
    """Analyze a parsed AST and return a mapping-compatible result."""

    def __init__(
        self,
        ast: dict[str, Any],
        *,
        modules: dict[str, ModuleSymbol] | None = None,
        module_name: str | None = None,
        native_symbols: tuple[FunctionSymbol | HandleSymbol, ...] = (),
    ):
        super().__init__(ast)
        self.modules = modules or {}
        self.module_name = module_name or "main"
        self._module_namespace = module_name
        self._native_symbols = native_symbols
        self.exported_symbols: dict[str, Any] = {}
        self.numeric_literals: dict[str, NumericLiteralSymbol] = {}
        self.exported_numeric_literals: dict[str, NumericLiteralSymbol] = {}
        self._predeclared_numeric_literal_nodes: set[int] = set()
        self._literal_expansion_stack: list[int] = []
        for index, node in enumerate(ast.get("body", [])):
            if node.type == ASTType.EXPORT_DECLARATION and node.value == "declaration":
                declaration = node.children[0]
                declaration.metadata["is_exported"] = True
                ast["body"][index] = declaration
        hoist_static_fields(ast.get("body", []))
        hoist_variants(ast.get("body", []))

    @staticmethod
    def _decorated_declaration(node: ASTNode) -> ASTNode:
        while node.type == ASTType.DECORATOR and node.children:
            node = node.children[0]
        return node

    def _register_builtins(self) -> None:
        self._declare_core_protocols()
        self.current_scope.define(
            "print",
            FunctionSymbol("print", FunctionType("print", parameters=(CALLABLE,), returns=NONE), is_builtin=True),
        )
        self.current_scope.define(
            "input",
            self._blocking_input_symbol(),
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
            FunctionSymbol("len", FunctionType("len", parameters=(CALLABLE,), returns=INT64), is_builtin=True),
        )
        for name in TASK_BUILTINS:
            self.current_scope.define(
                name,
                FunctionSymbol(name, FunctionType(name, parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True),
            )
        self.current_scope.define(
            "abs",
            FunctionSymbol("abs", FunctionType("abs", parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True),
        )
        self.current_scope.define(
            "hash",
            FunctionSymbol("hash", FunctionType("hash", parameters=(CALLABLE,), returns=INT64), is_builtin=True),
        )
        self.current_scope.define(
            "clone",
            FunctionSymbol("clone", FunctionType("clone", parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True),
        )
        self.current_scope.define(
            "reversed",
            FunctionSymbol(
                "reversed", FunctionType("reversed", parameters=(CALLABLE,), returns=CALLABLE), is_builtin=True
            ),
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
        for original in self._ast.get("body", []):
            node = self._decorated_declaration(original)
            if node.type not in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION, ASTType.EXTERN_DECLARATION}:
                continue
            self._signature_constants = {
                **self._top_level_compile_time_values,
                **self._signature_compile_time_values[id(node)],
            }
            name = node.value.name
            self._validate_effect_names(node)
            if self.current_scope.contains_local(name):
                existing = self.current_scope.lookup(name)
                if not (isinstance(existing, FunctionSymbol) and existing.is_builtin):
                    self._raise_error(f"Function '{name}' already declared", node, code="E0360")
            type_parameters = self._type_parameter_names(node.value.type_parameters, node)
            self._push_type_parameters(type_parameters, node.value.type_parameter_bounds)
            self._c_callback_parameter = node.type == ASTType.EXTERN_DECLARATION
            try:
                params = tuple(
                    self._type_from_ast(param.declared_type)
                    if param.declared_type is not None
                    else self._annotation_type(param.value, param.type_name)
                    for param in node.value.params
                )
            finally:
                self._c_callback_parameter = False
            returns = (
                self._type_from_ast(node.value.return_type_node)
                if node.value.return_type_node is not None
                else self._annotation_type(node.value.return_type, node.value.return_type_name)
            )
            self._pop_type_parameters()
            self._signature_constants = None
            returns = self._task_returns(node.value, returns)
            if node.type == ASTType.MAIN_DECLARATION:
                returns = INT32
            function_symbol = FunctionSymbol(
                name,
                FunctionType(
                    name,
                    params,
                    returns,
                    tuple(param.name for param in node.value.params),
                    tuple(param.default for param in node.value.params),
                    self._canonical_effects(node.value.effects),
                    pure=node.value.is_pure,
                ),
                declaration=node,
                type_parameters=type_parameters,
                type_parameter_bounds=node.value.type_parameter_bounds,
            )
            if node.type == ASTType.MAIN_DECLARATION:
                function_symbol.codegen_name = "main"
            else:
                function_symbol.codegen_name = linkable_codegen_name(self._module_namespace, name)
            if "extern_abi" in node.metadata:
                self._declare_c_function(node, function_symbol, decorated=original is not node)
            self.current_scope.define(name, function_symbol)
        for node in self._ast.get("body", []):
            node = self._decorated_declaration(node)
            if node.type in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}:
                symbol = self.current_scope.lookup(node.value.name)
                assert isinstance(symbol, FunctionSymbol)
                self._validate_type_parameter_bound_names(symbol, node)

    @staticmethod
    def _destructuring_sources(pattern, value):
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
            return {str(pattern.value): value}
        if pattern.type == ASTType.TUPLE_PATTERN and value.type == ASTType.TUPLE_LITERAL:
            return {
                name: source
                for child, item in zip(pattern.children, value.children)
                for name, source in SemanticAnalyzer._destructuring_sources(child, item).items()
            }
        return {}

    def _reject_names_of_none(self, sources):
        """Reject a name that a pattern gives to a literal None, whose Option type nothing tells."""
        for name, source in sources.items():
            if source.type == ASTType.NONE_LITERAL and self._node_type(source) == NONE:
                self._raise_error(
                    f"Cannot infer the type of '{name}' from None",
                    source,
                    code="E0300",
                    help=f"Declare it on its own, as in `let {name}: Option[int32] = None`, or write `_` for this part",
                )

    def _destructuring_expected_type(self, target, value=None):
        if target.type == ASTType.IDENTIFIER_PATTERN:
            symbol = self.current_scope.lookup(str(target.value))
            return symbol.type if isinstance(symbol, VariableSymbol) else None
        if target.type == ASTType.TUPLE_PATTERN:
            elements = []
            for index, child in enumerate(target.children):
                if child.type == ASTType.REST_PATTERN:
                    symbol = self.current_scope.lookup(str(child.value))
                    if isinstance(symbol, VariableSymbol) and isinstance(symbol.type, TupleType):
                        elements.extend(symbol.type.elements)
                    break
                item = (
                    value.children[index]
                    if value is not None and value.type == ASTType.TUPLE_LITERAL and index < len(value.children)
                    else None
                )
                elements.append(self._destructuring_expected_type(child, item))
            if any(element is not None for element in elements):
                return TupleType(tuple(element if element is not None else UnknownType() for element in elements))
        return None

    def _predeclare_classes(self) -> None:
        for node in self._ast.get("body", []):
            node = self._decorated_declaration(node)
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            if self.current_scope.contains_local(node.value):
                self._raise_error(f"Class '{node.value}' already declared", node, code="E0360")
            type_parameters = self._type_parameter_names(node.metadata.get("type_parameters", ()), node)
            bases = tuple(node.metadata.get("bases", ()))
            symbol = ClassSymbol(
                node.value,
                ClassType(node.value, bases),
                bases=bases,
                type_parameters=type_parameters,
                type_parameter_bounds=node.metadata.get("type_parameter_bounds", ()),
                is_abstract=bool(node.metadata.get("is_abstract", False)),
                declaration=node,
            )
            symbol.codegen_name = qualified_codegen_name(self._module_namespace, node.value)
            symbol.type = ClassType(symbol.codegen_name, bases)
            self.current_scope.define(node.value, symbol)
        for node in self._ast.get("body", []):
            node = self._decorated_declaration(node)
            if node.type == ASTType.CLASS_DECLARATION:
                class_symbol = self.current_scope.lookup(node.value)
                assert isinstance(class_symbol, ClassSymbol)
                self._validate_type_parameter_bound_names(class_symbol, node)
        self._import_qualified_bases()
        self._resolve_class_bases()
        self._validate_class_mro()

    def _import_qualified_bases(self) -> None:
        """Define `shapes.Box` in `class Sub(shapes.Box)` as a name of its own, as `from shapes import Box` would."""
        for node in map(self._decorated_declaration, self._ast.get("body", [])):
            for name in node.metadata.get("bases", ()) if node.type == ASTType.CLASS_DECLARATION else ():
                if "." not in name or self.current_scope.contains_local(name):
                    continue
                first, *members = name.split(".")
                symbol = self.current_scope.lookup(first)
                for member in members:
                    symbol = symbol.members.get(member) if isinstance(symbol, ModuleSymbol) else None
                if isinstance(symbol, ClassSymbol):
                    self.current_scope.define(name, symbol)

    def _predeclare_records(self) -> None:
        for node in self._ast.get("body", []):
            if node.type != ASTType.RECORD_DECLARATION:
                continue
            if self.current_scope.contains_local(node.value):
                noun = "Variant" if "enum" in node.metadata else "Record"
                self._raise_error(f"{noun} '{node.value}' already declared", node, code="E0360")
            type_parameters = self._type_parameter_names(node.metadata.get("type_parameters", ()), node)
            record_symbol = RecordSymbol(
                node.value,
                RecordType(self._record_codegen_name(node)),
                type_parameters=type_parameters,
                type_parameter_bounds=node.metadata.get("type_parameter_bounds", ()),
                declaration=node,
            )
            if node.metadata.get("repr_c"):
                record_symbol.type = CRecordType(record_symbol.type.name, node.value, record_symbol.fields)
            record_symbol.codegen_name = record_symbol.type.name
            self.current_scope.define(node.value, record_symbol)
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
                self._raise_error(f"Protocol '{name}' already declared", node, code="E0360")
            type_parameters = self._type_parameter_names(node.value.type_parameters, node)
            associated_types = tuple(
                member.value.name for member in node.children if member.type == ASTType.PROTOCOL_ASSOCIATED_TYPE
            )
            if len(set(associated_types)) != len(associated_types):
                duplicate = next(
                    name for index, name in enumerate(associated_types) if name in associated_types[:index]
                )
                self._raise_error(f"Duplicate associated type '{duplicate}'", node, code="E0360")
            protocol_symbol = ProtocolSymbol(
                name,
                ProtocolType(qualified_codegen_name(self._module_namespace, name), type_parameters),
                type_parameters=type_parameters,
                type_parameter_bounds=node.value.type_parameter_bounds,
                associated_types=associated_types,
                declaration=node,
            )
            protocol_symbol.codegen_name = qualified_codegen_name(self._module_namespace, name)
            self.current_scope.define(name, protocol_symbol)
        for node in self._ast.get("body", []):
            if node.type == ASTType.PROTOCOL_DECLARATION:
                symbol = self.current_scope.lookup(node.value.name)
                assert isinstance(symbol, ProtocolSymbol)
                self._validate_type_parameter_bound_names(symbol, node)

    def _resolve_class_bases(self) -> None:
        classes = {
            name: symbol for name, symbol in self.current_scope.symbols.items() if isinstance(symbol, ClassSymbol)
        }
        nodes = {
            node.value: node
            for node in map(self._decorated_declaration, self._ast.get("body", []))
            if node.type == ASTType.CLASS_DECLARATION
        }
        for name, symbol in classes.items():
            node = nodes.get(name)
            if node is None:
                continue
            self._push_type_parameters(symbol.type_parameters, symbol.type_parameter_bounds)
            try:
                base_types: list[SemanticType] = []
                substitutions: list[dict[str, SemanticType]] = []
                for base_node in node.metadata.get("base_type_arguments", ()):
                    base_name = str(base_node.value)
                    base_symbol = classes.get(base_name)
                    if base_symbol is None:
                        self._raise_error(f"Unknown base class '{base_name}'", node, code="E0361")
                    assert base_symbol is not None
                    arguments = (
                        tuple(self._type_from_ast(argument) for argument in base_node.children)
                        if base_node.type == ASTType.GENERIC_TYPE
                        else ()
                    )
                    expected = len(base_symbol.type_parameters)
                    if arguments and not expected:
                        self._raise_error(f"'{base_name}' is not a generic base", base_node, code="E0372")
                    if len(arguments) != expected:
                        self._raise_error(
                            f"Generic base '{base_name}' expects {expected} argument(s), got {len(arguments)}",
                            base_node,
                            code="E0372",
                        )
                    for argument, argument_node in zip(arguments, base_node.children, strict=True):
                        if argument.name == "Unknown" and argument_node.type == ASTType.IDENTIFIER:
                            self._raise_error(f"Unknown type '{argument_node.value}'", argument_node, code="E0361")
                    bindings = dict(zip(base_symbol.type_parameters, arguments, strict=True))
                    self._validate_type_parameter_bounds(base_symbol, bindings, base_node)
                    if arguments and not any(map(self._contains_type_parameter, arguments)):
                        self._deferred_generic_class_checks.append((base_symbol, bindings, base_node))
                    base_types.append(GenericType(base_symbol.type, arguments) if arguments else base_symbol.type)
                    substitutions.append(bindings)
                symbol.base_types = tuple(base_types)
                symbol.base_substitutions = tuple(substitutions)
                symbol.base_symbols = {}
                for base_name in symbol.bases:
                    resolved_base_symbol = self.current_scope.lookup(base_name)
                    if isinstance(resolved_base_symbol, ClassSymbol):
                        symbol.base_symbols[base_name] = resolved_base_symbol
            finally:
                self._pop_type_parameters()

    def _validate_class_mro(self) -> None:
        nodes: dict[str, ASTNode] = {}
        symbols: list[ClassSymbol] = []
        for node in map(self._decorated_declaration, self._ast.get("body", [])):
            symbol = self.current_scope.lookup(node.value) if node.type == ASTType.CLASS_DECLARATION else None
            if isinstance(symbol, ClassSymbol):
                symbols.append(symbol)
                nodes[symbol.unique_name] = node
        orders: dict[str, list[ClassSymbol]] = {}
        resolving: set[str] = set()

        def linearize(symbol: ClassSymbol) -> list[ClassSymbol]:
            name = symbol.unique_name
            if name not in nodes:
                return [symbol, *(symbol.base_symbols[base] for base in symbol.mro[1:])]
            if name in orders:
                return orders[name]
            if name in resolving:
                self._raise_error(f"Inheritance cycle involving '{symbol.name}'", nodes[name], code="E0377")
            resolving.add(name)
            bases = [symbol.base_symbols[base] for base in symbol.bases]
            pending = [linearize(base) for base in bases] + [bases]
            order = [symbol]
            while pending := [sequence for sequence in pending if sequence]:
                tails = {item.unique_name for sequence in pending for item in sequence[1:]}
                candidate = next((sequence[0] for sequence in pending if sequence[0].unique_name not in tails), None)
                if candidate is None:
                    self._raise_error(
                        f"Inconsistent method resolution order for '{symbol.name}'", nodes[name], code="E0377"
                    )
                assert candidate is not None
                order.append(candidate)
                pending = [
                    sequence[1:] if sequence[0].unique_name == candidate.unique_name else sequence
                    for sequence in pending
                ]
            resolving.remove(name)
            orders[name] = order
            return order

        for symbol in symbols:
            linearize(symbol)
        for symbol in symbols:
            self._name_class_bases(symbol, orders)

    @staticmethod
    def _name_class_bases(symbol: ClassSymbol, orders: dict[str, list[ClassSymbol]]) -> None:
        """Give every base one name in the resolution order of a class.

        A module may import a base under another name, or not see it at all, so two bases can share a name.
        """
        names = {symbol.unique_name: symbol.name}
        for name in symbol.bases:
            names.setdefault(symbol.base_symbols[name].unique_name, name)
        taken = set(names.values())
        bases = {}
        for base in orders[symbol.unique_name][1:]:
            name = names.get(base.unique_name, "")
            if not name:
                name = base.unique_name if base.name in taken else base.name
                taken.add(name)
            bases[name] = base
        symbol.base_symbols = bases
        # The type is shared by everything declared so far; it lists the names of the types that it converts to.
        object.__setattr__(symbol.type, "bases", tuple(base.type.name for base in bases.values()))
        symbol.mro = (symbol.name, *bases)

    def _analyze_module(self):
        self._register_builtins()
        for symbol in self._native_symbols:
            self.current_scope.define(symbol.name, symbol)
            if not getattr(symbol, "is_private_native", False):
                self.exported_symbols[symbol.name] = symbol
        self._predeclare_imports()
        if self.diagnostics:
            return self._finish()
        self._predeclare_effect_names()
        self._predeclare_protocols()
        self._predeclare_records()
        self._predeclare_enums()
        self._declare_refinements()
        self._predeclare_classes()
        self._resolve_result_types()
        self._mark_statements()
        self._lower_loop_contracts()
        self._add_derived_methods()
        self._lower_contracts()
        self._lower_row_tails()
        self._predeclare_effects()
        self._predeclare_compile_time_values()
        self._predeclare_effect_functions()
        self._bind_record_checks()
        self._bind_refinements()
        self._predeclare_numeric_literals()
        if self.diagnostics:
            return self._finish()
        self._analyze_bodies()
        self._check_derived_layouts(self._ast.get("body", []))
        self._report_class_keys()
        self._validate_numeric_literal_templates()
        self._check_static_field_order()
        if self.diagnostics:
            return self._finish()
        self._validate_record_cycles()
        self._validate_default_cycles()
        pending = list(self._ast.get("body", []))
        while pending:
            node = pending.pop()
            pending.extend(node.children)
            self._check_copies_end(self.node_types.get(id(node)), node, node)
        for node in self._ast.get("body", []):
            node = self._decorated_declaration(node)
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            class_symbol = self.current_scope.lookup(node.value)
            if isinstance(class_symbol, ClassSymbol):
                self._record_implicit_protocol_implementations(node, class_symbol)
        self._validate_effect_mro_contracts()
        self._validate_abstract_classes()
        self._validate_c_boundary()
        self._check_ownership()
        pending_nodes = list(self._ast.get("body", []))
        while pending_nodes:
            node = pending_nodes.pop()
            pending_nodes.extend(node.children)
            semantic_type = self.node_types.get(id(node))
            if semantic_type is None:
                continue
            try:
                self._validate_complex_collection_types(semantic_type, node)
            except SemanticError as error:
                self.diagnostics.append(error)
        self._report_open_literals()
        for node in self._open_results:
            result_type = self._node_type(node)
            if self._contains_unknown(result_type):
                missing = "error" if node.value == "Ok" else "success"
                try:
                    self._raise_error(
                        f"Cannot infer the {missing} type of '{node.value}'",
                        node,
                        code="E0373",
                        help=f"Give the value a Result type, such as `let value: Result[int32, string] = {node.value}(...)`",
                    )
                except SemanticError as error:
                    self.diagnostics.append(error)
        for node in self._ast.get("body", []):
            if node.metadata.get("is_exported"):
                if node.type == ASTType.DESTRUCTURING_DECLARATION:
                    for name in node.metadata["destructuring_names"]:
                        self.exported_symbols[name] = self.current_scope.lookup(name)
                    continue
                if node.type == ASTType.LITERAL_DECLARATION:
                    literal = self.numeric_literals.get(str(node.value))
                    if literal is not None:
                        self.exported_numeric_literals[str(node.value)] = literal
                    continue
                name = node.value.name if hasattr(node.value, "name") else str(node.value)
                symbol = self.current_scope.lookup(name)
                if symbol is not None:
                    self.exported_symbols[name] = symbol
        self.exported_symbols.update(self._ast.get("module_exports", {}))
        self.validate_callable_defaults()
        self._attach_specialization_body_types()
        return self._finish()

    def _attach_specialization_body_types(self) -> None:
        local_nodes = set()
        pending_nodes = list(self._ast.get("body", []))
        while pending_nodes:
            node = pending_nodes.pop()
            local_nodes.add(id(node))
            pending_nodes.extend(node.children)
        functions: dict[int, FunctionSymbol] = {}
        for symbol in self.current_scope.symbols.values():
            if isinstance(symbol, FunctionSymbol):
                functions[id(symbol)] = symbol
            elif isinstance(symbol, (ClassSymbol, ProtocolSymbol)):
                for method in symbol.methods.values():
                    functions[id(method)] = method
        for function in functions.values():
            declaration = function.declaration
            if not isinstance(declaration, ASTNode) or id(declaration) not in local_nodes:
                continue
            pending_nodes = [declaration]
            body_types = {}
            declaration_nodes = []
            while pending_nodes:
                node = pending_nodes.pop()
                declaration_nodes.append(node)
                semantic_type = self.node_types.get(id(node))
                if semantic_type is not None:
                    body_types[id(node)] = semantic_type
                pending_nodes.extend(node.children)
            declaration.metadata["specialization_node_types"] = body_types
            for nested in declaration_nodes:
                if nested is declaration or nested.type != ASTType.FUNCTION_DECLARATION:
                    continue
                nested_nodes = [nested]
                nested_types = {}
                while nested_nodes:
                    nested_node = nested_nodes.pop()
                    semantic_type = body_types.get(id(nested_node))
                    if semantic_type is not None:
                        nested_types[id(nested_node)] = semantic_type
                    nested_nodes.extend(nested_node.children)
                nested.metadata["specialization_node_types"] = nested_types

    def _predeclare_numeric_literals(self) -> None:
        for node in self._ast.get("body", []):
            if node.type != ASTType.LITERAL_DECLARATION:
                continue
            suffix = str(node.value)
            if suffix == "i":
                self.diagnostics.append(
                    SemanticError(
                        "Numeric literal suffix 'i' is reserved for complex literals",
                        line=node.token.line if node.token else None,
                        column=node.token.column if node.token else None,
                        code="E0383",
                    )
                )
                continue
            if suffix in self.numeric_literals:
                token = node.metadata.get("suffix_token", node.token)
                self.diagnostics.append(
                    SemanticError(
                        f"Numeric literal suffix '{suffix}' already declared or imported",
                        line=token.line if token else None,
                        column=token.column if token else None,
                        code="E0360",
                    )
                )
                continue

            conversion = node.children[1]
            placeholders = self._numeric_literal_placeholders(conversion)
            if not placeholders:
                token = node.metadata.get("suffix_token", node.token)
                self.diagnostics.append(
                    SemanticError(
                        "Numeric literal conversion must contain '$value'",
                        line=token.line if token else None,
                        column=token.column if token else None,
                        code="E0383",
                    )
                )
                continue
            try:
                declared_type = self._type_from_ast(node.children[0])
            except SemanticError as error:
                self.diagnostics.append(error)
                continue
            if isinstance(declared_type, UnknownType) or self._contains_unknown(declared_type):
                self.diagnostics.append(
                    SemanticError(
                        f"Unknown result type for numeric literal suffix '{suffix}'",
                        line=node.token.line if node.token else None,
                        column=node.token.column if node.token else None,
                        code="E0361",
                    )
                )
                continue

            self.numeric_literals[suffix] = NumericLiteralSymbol(
                name=suffix,
                type=declared_type,
                conversion=conversion,
                declaration=node,
                module_name=self.module_name,
                origin_scope=self.current_scope,
                origin_literals=self.numeric_literals,
            )
            self._predeclared_numeric_literal_nodes.add(id(node))

    @staticmethod
    def _numeric_literal_placeholders(node: ASTNode) -> list[ASTNode]:
        placeholders = [node] if node.type == ASTType.NUMERIC_VALUE_PLACEHOLDER else []
        if isinstance(node.value, ASTNode):
            placeholders.extend(SemanticAnalyzer._numeric_literal_placeholders(node.value))
        for child in node.children:
            if isinstance(child, ASTNode):
                placeholders.extend(SemanticAnalyzer._numeric_literal_placeholders(child))
        return placeholders

    def _predeclare_imports(self) -> None:
        imports = [node for node in self._ast.get("body", []) if node.type == ASTType.IMPORT_STATEMENT]
        # Bind explicitly imported parents before extending their local namespaces.
        imports.sort(key=lambda node: 0 if node.children or node.metadata.get("alias") else node.value.count("."))
        for node in imports:
            try:
                self._visit_ImportStatement(node)
            except SemanticError as error:
                self.diagnostics.append(error)
                self._error_nodes.add(id(node))
            self._predeclared_imports.add(id(node))

    def _validate_record_cycles(self) -> None:
        records: dict[str, RecordSymbol] = {}
        unique_records: dict[int, RecordSymbol] = {}
        for name, symbol in self.current_scope.symbols.items():
            if isinstance(symbol, RecordSymbol):
                records[name] = symbol
                records[symbol.codegen_name or name] = symbol
                unique_records[id(symbol)] = symbol
        nodes = {node.value: node for node in self._ast.get("body", []) if node.type == ASTType.RECORD_DECLARATION}
        for symbol in unique_records.values():
            if symbol.codegen_name and symbol.declaration is not None:
                nodes[symbol.codegen_name] = symbol.declaration

        finite: set[SemanticType] = set()

        def record_name(semantic_type: SemanticType) -> str | None:
            if isinstance(semantic_type, RecordType):
                return semantic_type.name
            if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType):
                return semantic_type.base.name
            return None

        def visit_record(record_type: SemanticType, path: tuple[SemanticType, ...], node: ASTNode) -> None:
            name = record_name(record_type)
            if name is None:
                return
            ancestors = [ancestor for ancestor in path if record_name(ancestor) == name]
            if record_type in ancestors or too_deep_to_specialize(record_type):
                self._raise_error(f"Recursive record field involving '{name}'", node, code="E0379")
            symbol = records.get(name)
            if symbol is None or record_type in finite:
                return
            bindings = (
                dict(zip(symbol.type_parameters, record_type.arguments, strict=True))
                if isinstance(record_type, GenericType)
                else {}
            )
            next_path = (*path, record_type)
            for field in symbol.fields.values():
                visit_type(self._substitute_type(field.type, bindings), next_path, node)
            finite.add(record_type)

        def visit_type(semantic_type: SemanticType, path: tuple[SemanticType, ...], node: ASTNode) -> None:
            if record_name(semantic_type) is not None:
                visit_record(semantic_type, path, node)
                return
            if isinstance(semantic_type, (ArrayType, CollectionType, IteratorType, OptionType)):
                nested = semantic_type.element if hasattr(semantic_type, "element") else semantic_type.inner
                visit_type(nested, path, node)
            elif isinstance(semantic_type, ResultType):
                visit_type(semantic_type.success, path, node)
                visit_type(semantic_type.error, path, node)
            elif isinstance(semantic_type, MapType):
                visit_type(semantic_type.key, path, node)
                visit_type(semantic_type.value, path, node)
            elif isinstance(semantic_type, TupleType):
                for element in semantic_type.elements:
                    visit_type(element, path, node)
            elif isinstance(semantic_type, UnionType):
                for member in semantic_type.members:
                    visit_type(member, path, node)
            else:
                for argument in persistent_arguments(semantic_type) or ():
                    visit_type(argument, path, node)

        for symbol in unique_records.values():
            node = symbol.declaration or nodes[symbol.name]
            visit_record(symbol.type, (), node)

    def _check_copies_end(self, semantic_type: SemanticType | None, value: ASTNode, node: ASTNode) -> None:
        """Reject a collection whose frozen copies could have no end; ``node`` gets the error."""
        if isinstance(semantic_type, TupleType) and (direct := value.metadata.get("direct_elements")):
            # No tuple keeps these elements, so nothing copies them.
            semantic_type = TupleType(semantic_type.elements[direct:])
        if (
            isinstance(semantic_type, (ArrayType, CollectionType, MapType, TupleType, IteratorType))
            and semantic_type not in self._finite_copies
        ):
            self._validate_class_field_cycles((semantic_type,), node)
            self._finite_copies.add(semantic_type)

    def _validate_class_field_cycles(self, roots: tuple[SemanticType, ...], node: ASTNode) -> None:
        """Reject class graphs without a finite snapshot.

        Lists, sets, maps and arrays hold objects themselves, so a class may contain a
        list of its own type. Tuples and records store frozen copies: `frozen` is true
        below them, and a class that reaches itself there is an error.
        """
        classes: dict[str, ClassSymbol] = {}
        records: dict[str, RecordSymbol] = {}
        # A value of an imported type can arrive without an import of its name.
        for name, symbol in chain(
            *(module.codegen_symbols.items() for module in self.modules.values()), self.current_scope.symbols.items()
        ):
            if isinstance(symbol, ClassSymbol):
                classes[name] = classes[symbol.codegen_name or name] = symbol
            elif isinstance(symbol, RecordSymbol):
                records[name] = records[symbol.codegen_name or name] = symbol

        finite: set[tuple[SemanticType, bool]] = set()

        def visit_class(class_type: SemanticType, path: tuple[tuple[SemanticType, bool], ...], frozen: bool) -> None:
            if isinstance(class_type, ClassType):
                name = class_type.name
            else:
                assert isinstance(class_type, GenericType) and isinstance(class_type.base, ClassType)
                name = class_type.base.name
            if (frozen and (class_type, True) in path) or too_deep_to_specialize(class_type):
                self._raise_error(f"Recursive class field involving '{name}'", node, code="E0379")
            if (held := persistent_arguments(class_type)) is not None:
                # Its nodes refer only to older nodes, so a copy ends when the copies of its elements do.
                for argument in held:
                    visit_type(argument, path, frozen)
                return
            symbol = classes.get(name)
            if symbol is None or (class_type, frozen) in finite or (class_type, frozen) in path:
                return
            next_path = (*path, (class_type, frozen))
            for owner_name in (name, *symbol.mro[1:]):
                owner = classes.get(owner_name) or symbol.base_symbols.get(owner_name)
                if owner is None:
                    continue
                bindings = (
                    self._base_type_bindings(symbol, owner_name, class_type)
                    if owner_name != name
                    else (
                        dict(zip(symbol.type_parameters, class_type.arguments, strict=True))
                        if isinstance(class_type, GenericType)
                        else {}
                    )
                )
                for attribute in owner.attributes.values():
                    field_type = self._substitute_type(attribute.type, bindings)
                    visit_type(field_type, next_path, frozen)
            finite.add((class_type, frozen))

        def visit_record(
            name: str, bindings: dict[str, SemanticType], path: tuple[tuple[SemanticType, bool], ...]
        ) -> None:
            symbol = records.get(name)
            if symbol is None:
                return
            record_type: SemanticType = (
                GenericType(symbol.type, tuple(bindings[parameter] for parameter in symbol.type_parameters))
                if bindings
                else RecordType(name)
            )
            if (record_type, True) in path or too_deep_to_specialize(record_type):
                self._raise_error(f"Recursive record field involving '{name}'", node, code="E0379")
            if (record_type, True) in finite:
                return
            next_path = (*path, (record_type, True))
            for field in symbol.fields.values():
                field_type = self._substitute_type(field.type, bindings)
                visit_type(field_type, next_path, True)
            finite.add((record_type, True))

        def visit_type(semantic_type: SemanticType, path: tuple[tuple[SemanticType, bool], ...], frozen: bool) -> None:
            if isinstance(semantic_type, ClassType):
                visit_class(semantic_type, path, frozen)
                return
            if isinstance(semantic_type, GenericType):
                if isinstance(semantic_type.base, ClassType):
                    visit_class(semantic_type, path, frozen)
                    return
                if isinstance(semantic_type.base, RecordType):
                    symbol = records.get(semantic_type.base.name)
                    bindings = (
                        dict(zip(symbol.type_parameters, semantic_type.arguments, strict=True))
                        if symbol is not None
                        else {}
                    )
                    visit_record(semantic_type.base.name, bindings, path)
                    return
            if isinstance(semantic_type, RecordType):
                visit_record(semantic_type.name, {}, path)
                return
            if isinstance(semantic_type, (ArrayType, CollectionType, IteratorType, OptionType)):
                nested = semantic_type.element if hasattr(semantic_type, "element") else semantic_type.inner
                visit_type(nested, path, frozen)
            elif isinstance(semantic_type, ResultType):
                visit_type(semantic_type.success, path, frozen)
                visit_type(semantic_type.error, path, frozen)
            elif isinstance(semantic_type, MapType):
                visit_type(semantic_type.key, path, frozen)
                visit_type(semantic_type.value, path, frozen)
            elif isinstance(semantic_type, TupleType):
                for element in semantic_type.elements:
                    visit_type(element, path, True)
            elif isinstance(semantic_type, UnionType):
                for member in semantic_type.members:
                    visit_type(member, path, frozen)

        for root in roots:
            visit_type(root, (), False)

    def _validate_abstract_classes(self) -> None:
        """Reject concrete classes that retain abstract methods."""
        nodes = {
            node.value: node
            for node in map(self._decorated_declaration, self._ast.get("body", []))
            if node.type == ASTType.CLASS_DECLARATION
        }
        for name, symbol in self.current_scope.symbols.items():
            if not isinstance(symbol, ClassSymbol) or symbol.is_abstract:
                continue
            abstract_methods: dict[str, FunctionSymbol] = {}
            for owner_name in reversed(symbol.mro or (name,)):
                owner = symbol if owner_name == symbol.name else symbol.base_symbols.get(owner_name)
                if not isinstance(owner, ClassSymbol):
                    scoped_owner = self.current_scope.lookup(owner_name)
                    owner = scoped_owner if isinstance(scoped_owner, ClassSymbol) else None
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
                    code="E0377",
                )

    def _predeclare_compile_time_values(self) -> None:
        """Snapshot top-level integer bindings before function signatures resolve.

        A binding stays known until an earlier statement may write to it, directly or through a call.
        """
        body = self._ast.get("body", [])
        constants = self._top_level_compile_time_values
        symbols = self.current_scope.symbols
        for name, symbol in symbols.items():
            if isinstance(symbol, VariableSymbol) and symbol.compile_time_integer is not None:
                constants.setdefault(name, symbol.compile_time_integer)
        called_writes = self._called_function_writes(body)
        self._signature_compile_time_values: dict[int, dict[str, int]] = {}
        self._signature_constants = constants
        for node in body:
            declaration = self._decorated_declaration(node)
            if declaration.type in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION, ASTType.EXTERN_DECLARATION}:
                annotations = [parameter.declared_type for parameter in declaration.value.params]
                annotations.append(declaration.value.return_type_node)
                self._signature_compile_time_values[id(declaration)] = {
                    name: constants[name]
                    for name in (
                        str(item.value) for item in self._run_nodes([item for item in annotations if item is not None])
                    )
                    if name in constants
                }
            if declaration.type in DEFINITIONS:
                continue
            written = self._written_names([node])
            if any(item.type in CALLS for item in self._run_nodes([node])):
                written |= called_writes
            for name in written:
                symbol = symbols.get(name)
                for alias in [alias for alias, other in symbols.items() if other is symbol] if symbol else [name]:
                    constants.pop(alias, None)
            try:
                if node.type == ASTType.DESTRUCTURING_DECLARATION:
                    constants.update(self._destructuring_constant_values(node.children[1], node.children[0]))
                elif node.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} and node.children:
                    value = self._constant_integer(node.children[0])
                    if value is not None:
                        constants[node.value.name] = value
            except SemanticError as error:
                self._record_semantic_error(node, error)
        self._signature_constants = None

    def _called_function_writes(self, body: list[ASTNode]) -> set[str]:
        """Collect the outer names that some function of this module writes."""
        names = set()
        for node in self._run_nodes(body, lambdas=True):
            if node.type in {ASTType.FUNCTION_DECLARATION, ASTType.CLASS_METHOD, ASTType.LAMBDA_EXPRESSION}:
                function = node.value.fn if node.type == ASTType.CLASS_METHOD else node.value
                declared = {parameter.name for parameter in function.params}
                declared.update(
                    item.value.name
                    for item in self._run_nodes(node.children, lambdas=True)
                    if item.type == ASTType.VARIABLE_DECLARATION
                )
                names |= self._written_names(node.children, lambdas=True) - declared
        return names


__all__ = ["SemanticAnalyzer"]
