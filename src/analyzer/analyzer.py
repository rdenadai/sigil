"""Public semantic analyzer facade."""

from __future__ import annotations

from typing import Any

from src.analyzer.base import AnalyzerBase
from src.analyzer.classes import (
    ConstructorAnalyzerMixin,
    DeriveAnalyzerMixin,
    ReceiverAliasAnalyzerMixin,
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
from src.analyzer.expressions.method_values import MethodValueAnalyzerMixin
from src.analyzer.effects import EffectsAnalyzerMixin
from src.analyzer.ffi import ForeignFunctionAnalyzerMixin
from src.analyzer.generators import GeneratorAnalyzerMixin
from src.analyzer.generics import GenericAnalyzerMixin
from src.analyzer.json_methods.analysis import JsonAnalyzerMixin
from src.analyzer.junctions import JunctionAnalyzerMixin
from src.analyzer.ownership import OwnershipAnalyzerMixin
from src.analyzer.program import ClassHierarchyMixin, PredeclarationMixin, TypeCycleMixin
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
)
from src.analyzer.types import CALLABLE, INT64, NONE, FunctionType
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
from src.analyzer.type_aliases import TypeAliasMixin
from src.analyzer.unions import UnionAnalyzerMixin
from src.analyzer.workers import WorkerAnalyzerMixin


class SemanticAnalyzer(
    TypeAliasMixin,
    PredeclarationMixin,
    ClassHierarchyMixin,
    TypeCycleMixin,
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
    MethodValueAnalyzerMixin,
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
    ReceiverAliasAnalyzerMixin,
    StaticFieldAnalyzerMixin,
    ConstructorAnalyzerMixin,
    JsonAnalyzerMixin,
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

    def _analyze_module(self):
        self._register_builtins()
        for symbol in self._native_symbols:
            self.current_scope.define(symbol.name, symbol)
            if not getattr(symbol, "is_private_native", False):
                self.exported_symbols[symbol.name] = symbol
        self._predeclare_imports()
        if self.diagnostics:
            return self._finish()
        self._predeclare_aliases()
        self._predeclare_effect_names()
        self._predeclare_protocols()
        self._predeclare_records()
        self._predeclare_enums()
        self._declare_refinements()
        self._predeclare_classes()
        self._resolve_result_types()
        self._mark_statements()
        self._lower_loop_contracts()
        self._add_json_functions()
        self._add_derived_methods()
        self._lower_contracts()
        self._lower_row_tails()
        self._predeclare_effects()
        self._predeclare_compile_time_values()
        self._check_aliases()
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


__all__ = ["SemanticAnalyzer"]
