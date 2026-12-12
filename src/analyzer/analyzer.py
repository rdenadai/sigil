"""Public semantic analyzer facade."""

from __future__ import annotations

from typing import Any

from src.analyzer.base import AnalyzerBase
from src.analyzer.collections import CollectionAnalyzerMixin
from src.analyzer.decorators import DecoratorAnalyzerMixin
from src.analyzer.patterns import PatternAnalyzerMixin
from src.analyzer.records import RecordAnalyzerMixin
from src.analyzer.expressions import ExpressionAnalyzerMixin
from src.analyzer.effects import EffectsAnalyzerMixin
from src.analyzer.generics import GenericAnalyzerMixin
from src.analyzer.junctions import JunctionAnalyzerMixin
from src.analyzer.schema import SemanticError
from src.analyzer.statements import StatementAnalyzerMixin
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    ModuleSymbol,
    NumericLiteralSymbol,
    ProtocolSymbol,
    RecordSymbol,
    VariableSymbol,
    qualified_codegen_name,
)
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
    JunctionType,
    IteratorType,
    ProtocolType,
    RecordType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnknownType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType
from src.analyzer.destructuring import DestructuringAnalyzerMixin


class SemanticAnalyzer(
    DestructuringAnalyzerMixin,
    JunctionAnalyzerMixin,
    EffectsAnalyzerMixin,
    DecoratorAnalyzerMixin,
    CollectionAnalyzerMixin,
    RecordAnalyzerMixin,
    PatternAnalyzerMixin,
    GenericAnalyzerMixin,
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
    ):
        super().__init__(ast)
        self.modules = modules or {}
        self.module_name = module_name or "main"
        self._module_namespace = module_name
        self.exported_symbols: dict[str, Any] = {}
        self.numeric_literals: dict[str, NumericLiteralSymbol] = {}
        self.exported_numeric_literals: dict[str, NumericLiteralSymbol] = {}
        self._predeclared_numeric_literal_nodes: set[int] = set()
        self._literal_expansion_stack: list[int] = []
        self._predeclare_unknown_names: set[str] = set()
        for index, node in enumerate(ast.get("body", [])):
            if node.type == ASTType.EXPORT_DECLARATION and node.value == "declaration":
                declaration = node.children[0]
                declaration.metadata["is_exported"] = True
                ast["body"][index] = declaration

    @staticmethod
    def _decorated_declaration(node: ASTNode) -> ASTNode:
        while node.type == ASTType.DECORATOR and node.children:
            node = node.children[0]
        return node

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
            node = self._decorated_declaration(node)
            if node.type not in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}:
                continue
            saved_constants = self._top_level_compile_time_values
            names, snapshot = self._signature_compile_time_values[id(node)]
            unknown = self._signature_unknown_names[id(node)]
            saved_unknown = self._predeclare_unknown_names
            self._predeclare_unknown_names = unknown
            self._predeclare_constant_environment = True
            self._top_level_compile_time_values = {
                name: snapshot[name] if name in snapshot else saved_constants[name]
                for name in names
                if name not in unknown and (name in snapshot or name in saved_constants)
            }
            name = node.value.name
            self._validate_effect_names(node)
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
            self._top_level_compile_time_values = saved_constants
            self._predeclare_unknown_names = saved_unknown
            self._predeclare_constant_environment = False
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
                ),
                declaration=node,
                type_parameters=type_parameters,
                type_parameter_bounds=node.value.type_parameter_bounds,
            )
            if node.type == ASTType.MAIN_DECLARATION:
                function_symbol.codegen_name = "main"
            else:
                function_symbol.codegen_name = qualified_codegen_name(self._module_namespace, name)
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
                self._raise_error(f"Class '{node.value}' already declared", node)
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
        self._resolve_class_bases()
        self._validate_class_mro()

    def _predeclare_records(self) -> None:
        for node in self._ast.get("body", []):
            if node.type != ASTType.RECORD_DECLARATION:
                continue
            if self.current_scope.contains_local(node.value):
                self._raise_error(f"Record '{node.value}' already declared", node)
            type_parameters = self._type_parameter_names(node.metadata.get("type_parameters", ()), node)
            record_symbol = RecordSymbol(
                node.value,
                RecordType(qualified_codegen_name(self._module_namespace, node.value)),
                type_parameters=type_parameters,
                type_parameter_bounds=node.metadata.get("type_parameter_bounds", ()),
                declaration=node,
            )
            record_symbol.codegen_name = qualified_codegen_name(self._module_namespace, node.value)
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
                symbol.base_symbols = {}
                for base_name in symbol.bases:
                    resolved_base_symbol = self.current_scope.lookup(base_name)
                    if isinstance(resolved_base_symbol, ClassSymbol):
                        symbol.base_symbols[base_name] = resolved_base_symbol
                        symbol.base_symbols.update(resolved_base_symbol.base_symbols)
            finally:
                self._forwarded_type_parameter_bounds = {}
                self._pop_type_parameters()

    def _validate_class_mro(self) -> None:
        classes = {
            name: symbol for name, symbol in self.current_scope.symbols.items() if isinstance(symbol, ClassSymbol)
        }
        nodes = {
            node.value: node
            for node in map(self._decorated_declaration, self._ast.get("body", []))
            if node.type == ASTType.CLASS_DECLARATION
        }
        resolving: set[str] = set()

        def linearize(name: str) -> tuple[str, ...]:
            symbol = classes[name]
            if name not in nodes:
                inherited_mro = symbol.mro or (symbol.name, *symbol.bases)
                return (name, *inherited_mro[1:]) if symbol.name != name else inherited_mro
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
        self._predeclare_imports()
        if self.diagnostics:
            return self._finish()
        self._predeclare_effect_names()
        self._predeclare_protocols()
        self._predeclare_records()
        self._predeclare_classes()
        self._predeclare_effects()
        self._predeclare_compile_time_values()
        self._predeclare_effect_functions()
        self._predeclare_numeric_literals()
        if self.diagnostics:
            return self._finish()
        super().analyze()
        self._validate_numeric_literal_templates()
        if self.diagnostics:
            return self._finish()
        self._validate_record_cycles()
        pending = list(self._ast.get("body", []))
        while pending:
            node = pending.pop()
            pending.extend(node.children)
            semantic_type = self.node_types.get(id(node))
            if isinstance(semantic_type, (ArrayType, CollectionType, MapType, TupleType, IteratorType)):
                self._validate_class_field_cycles((semantic_type,), node)
        for node in self._ast.get("body", []):
            node = self._decorated_declaration(node)
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            class_symbol = self.current_scope.lookup(node.value)
            if isinstance(class_symbol, ClassSymbol):
                self._record_implicit_protocol_implementations(node, class_symbol)
        self._validate_effect_mro_contracts()
        self._validate_abstract_classes()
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
        for node in self._ast.get("body", []):
            if node.type == ASTType.IMPORT_STATEMENT:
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

        def type_depth(semantic_type: SemanticType) -> int:
            if isinstance(semantic_type, GenericType):
                return 1 + sum(type_depth(argument) for argument in semantic_type.arguments)
            if isinstance(semantic_type, (ArrayType, CollectionType, IteratorType, OptionType)):
                nested = semantic_type.element if hasattr(semantic_type, "element") else semantic_type.inner
                return 1 + type_depth(nested)
            if isinstance(semantic_type, ResultType):
                return 1 + type_depth(semantic_type.success) + type_depth(semantic_type.error)
            if isinstance(semantic_type, MapType):
                return 1 + type_depth(semantic_type.key) + type_depth(semantic_type.value)
            if isinstance(semantic_type, TupleType):
                return 1 + sum(type_depth(element) for element in semantic_type.elements)
            if isinstance(semantic_type, UnionType):
                return 1 + sum(type_depth(member) for member in semantic_type.members)
            return 1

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
            if any(
                record_type == ancestor or type_depth(record_type) >= type_depth(ancestor) for ancestor in ancestors
            ):
                self._raise_error(f"Recursive record field involving '{name}'", node)
            symbol = records.get(name)
            if symbol is None:
                return
            bindings = (
                dict(zip(symbol.type_parameters, record_type.arguments, strict=True))
                if isinstance(record_type, GenericType)
                else {}
            )
            next_path = (*path, record_type)
            for field in symbol.fields.values():
                visit_type(self._substitute_type(field.type, bindings), next_path, node)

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

        for symbol in unique_records.values():
            node = symbol.declaration or nodes[symbol.name]
            visit_record(symbol.type, (), node)

    def _validate_class_field_cycles(self, roots: tuple[SemanticType, ...], node: ASTNode) -> None:
        classes: dict[str, ClassSymbol] = {}
        for name, symbol in self.current_scope.symbols.items():
            if isinstance(symbol, ClassSymbol):
                classes[name] = symbol
                classes[symbol.codegen_name or name] = symbol
        records = {
            name: symbol for name, symbol in self.current_scope.symbols.items() if isinstance(symbol, RecordSymbol)
        }
        for symbol in tuple(records.values()):
            records[symbol.codegen_name or symbol.name] = symbol

        def class_name(semantic_type: SemanticType) -> str | None:
            if isinstance(semantic_type, ClassType):
                return semantic_type.name
            if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType):
                return semantic_type.base.name
            return None

        def type_depth(semantic_type: SemanticType) -> int:
            if isinstance(semantic_type, GenericType):
                return 1 + sum(type_depth(argument) for argument in semantic_type.arguments)
            if isinstance(semantic_type, (ArrayType, CollectionType, IteratorType, OptionType)):
                nested = semantic_type.element if hasattr(semantic_type, "element") else semantic_type.inner
                return 1 + type_depth(nested)
            if isinstance(semantic_type, ResultType):
                return 1 + type_depth(semantic_type.success) + type_depth(semantic_type.error)
            if isinstance(semantic_type, MapType):
                return 1 + type_depth(semantic_type.key) + type_depth(semantic_type.value)
            if isinstance(semantic_type, TupleType):
                return 1 + sum(type_depth(element) for element in semantic_type.elements)
            if isinstance(semantic_type, UnionType):
                return 1 + sum(type_depth(member) for member in semantic_type.members)
            return 1

        def visit_class(class_type: SemanticType, path: tuple[SemanticType, ...]) -> None:
            if isinstance(class_type, ClassType):
                name = class_type.name
            else:
                assert isinstance(class_type, GenericType) and isinstance(class_type.base, ClassType)
                name = class_type.base.name
            ancestors = [ancestor for ancestor in path if class_name(ancestor) == name]
            if any(class_type == ancestor or type_depth(class_type) >= type_depth(ancestor) for ancestor in ancestors):
                self._raise_error(f"Recursive class field involving '{name}'", node)
            symbol = classes.get(name)
            if symbol is None:
                return
            next_path = (*path, class_type)
            for owner_name in (name, *symbol.mro[1:]):
                owner = classes.get(owner_name)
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
                    visit_type(field_type, next_path)

        def visit_record(name: str, bindings: dict[str, SemanticType], path: tuple[SemanticType, ...]) -> None:
            symbol = records.get(name)
            if symbol is None:
                return
            record_type: SemanticType = (
                GenericType(symbol.type, tuple(bindings[parameter] for parameter in symbol.type_parameters))
                if bindings
                else RecordType(name)
            )
            ancestors = [
                ancestor
                for ancestor in path
                if isinstance(ancestor, RecordType)
                and ancestor.name == name
                or isinstance(ancestor, GenericType)
                and isinstance(ancestor.base, RecordType)
                and ancestor.base.name == name
            ]
            if any(
                record_type == ancestor or type_depth(record_type) >= type_depth(ancestor) for ancestor in ancestors
            ):
                self._raise_error(f"Recursive record field involving '{name}'", node)
            next_path = (*path, record_type)
            for field in symbol.fields.values():
                field_type = self._substitute_type(field.type, bindings)
                visit_type(field_type, next_path)

        def visit_type(semantic_type: SemanticType, path: tuple[SemanticType, ...]) -> None:
            if isinstance(semantic_type, ClassType):
                visit_class(semantic_type, path)
                return
            if isinstance(semantic_type, GenericType):
                if isinstance(semantic_type.base, ClassType):
                    visit_class(semantic_type, path)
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
                visit_type(nested, path)
            elif isinstance(semantic_type, ResultType):
                visit_type(semantic_type.success, path)
                visit_type(semantic_type.error, path)
            elif isinstance(semantic_type, MapType):
                visit_type(semantic_type.key, path)
                visit_type(semantic_type.value, path)
            elif isinstance(semantic_type, TupleType):
                for element in semantic_type.elements:
                    visit_type(element, path)
            elif isinstance(semantic_type, UnionType):
                for member in semantic_type.members:
                    visit_type(member, path)

        for root in roots:
            visit_type(root, ())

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
                )

    def _predeclare_junction_alias(self, node: ASTNode, seen: set[str]) -> bool | None:
        visited: set[str] = set()
        result: bool | None
        while node.type == ASTType.IDENTIFIER:
            name = str(node.value)
            symbol = self.current_scope.lookup(name)
            if isinstance(symbol, VariableSymbol) and not isinstance(symbol.type, UnknownType):
                result = isinstance(symbol.type, JunctionType)
                break
            if name in seen or name in visited:
                return None
            if name in self._predeclare_junction_aliases:
                result = self._predeclare_junction_aliases[name]
                break
            visited.add(name)
            declaration = self._predeclare_variable_nodes.get(name)
            if declaration is None:
                return None
            annotation = declaration.value.declared_type
            if annotation is not None:
                result = annotation.type == ASTType.JUNCTION_TYPE
                break
            if not declaration.children:
                return None
            node = declaration.children[0]
        else:
            result = self._predeclare_junction_result(node, seen | visited)
        if result is not None:
            self._predeclare_junction_aliases.update(dict.fromkeys(visited, result))
        return result

    def _predeclare_compile_time_values(self) -> None:
        """Snapshot top-level integer bindings before function signatures resolve."""
        self._signature_compile_time_values = {}
        self._signature_unknown_names = {}
        self._predeclare_constant_environment = True
        self._predeclare_unknown_names = set()
        self._predeclare_junction_aliases: dict[str, bool] = {}
        self._predeclare_variable_nodes: dict[str, ASTNode] = {}
        for node in self._ast.get("body", []):
            if node.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                self._predeclare_variable_nodes.setdefault(node.value.name, node)
        for name, symbol in self.current_scope.symbols.items():
            if isinstance(symbol, VariableSymbol) and symbol.compile_time_integer is not None:
                self._top_level_compile_time_values.setdefault(name, symbol.compile_time_integer)
        for node in self._ast.get("body", []):
            declaration = self._decorated_declaration(node)
            if declaration.type in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}:
                pending = [parameter.declared_type for parameter in declaration.value.params]
                pending.append(declaration.value.return_type_node)
                names = set()
                while pending:
                    annotation = pending.pop()
                    if not isinstance(annotation, ASTNode):
                        continue
                    if annotation.type == ASTType.IDENTIFIER:
                        names.add(str(annotation.value))
                    pending.extend(annotation.children)
                self._signature_compile_time_values[id(declaration)] = (
                    names,
                    {
                        name: self._top_level_compile_time_values[name]
                        for name in names
                        if name in self._top_level_compile_time_values
                    },
                )
                self._signature_unknown_names[id(declaration)] = names & self._predeclare_unknown_names
            if node.type == ASTType.DESTRUCTURING_DECLARATION:
                self._top_level_compile_time_values.update(
                    self._predeclare_destructuring_constants(node.children[1], node.children[0])
                )
                continue
            if node.type == ASTType.DESTRUCTURING_ASSIGNMENT:
                constants = self._predeclare_destructuring_constants(node.children[1], node.children[0])
                pending = [node.children[1]]
                while pending:
                    pattern = pending.pop()
                    if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN} and pattern.value != "_":
                        name = str(pattern.value)
                        resolved_symbol = self.current_scope.lookup(name)
                        aliases = (
                            [
                                alias
                                for alias, candidate in self.current_scope.symbols.items()
                                if candidate is resolved_symbol
                            ]
                            if resolved_symbol is not None
                            else [name]
                        )
                        for alias in aliases:
                            self._top_level_compile_time_values.pop(alias, None)
                            if name in constants:
                                self._top_level_compile_time_values[alias] = constants[name]
                                self._predeclare_unknown_names.discard(alias)
                            else:
                                self._predeclare_unknown_names.add(alias)
                    pending.extend(pattern.children)
                continue
            if node.type in {
                ASTType.COALESCE_EXPRESSION,
                ASTType.SAFE_MEMBER_EXPRESSION,
                ASTType.LOGICAL_EXPRESSION,
                ASTType.CALL_EXPRESSION,
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.TERNARY_EXPRESSION,
                ASTType.UNARY_EXPRESSION,
                ASTType.ASSIGNMENT_EXPRESSION,
            }:
                self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), node)
                continue
            if node.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION} or not node.children:
                continue
            self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), node.children[0])
            value = self._constant_integer(node.children[0])
            if value is not None:
                self._top_level_compile_time_values[node.value.name] = value
        self._predeclare_constant_environment = False


__all__ = ["SemanticAnalyzer"]
