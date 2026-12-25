"""The names of a module, declared before any body is analyzed."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.schema import SemanticError
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    ModuleSymbol,
    NumericLiteralSymbol,
    ProtocolSymbol,
    RecordSymbol,
    VariableSymbol,
    linkable_codegen_name,
    qualified_codegen_name,
)
from src.analyzer.types import (
    INT32,
    NONE,
    ClassType,
    FunctionType,
    ProtocolType,
    CRecordType,
    RecordType,
    TupleType,
    UnknownType,
)
from src.parser.generics import type_place
from src.parser.schema import ASTNode, ASTType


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


class PredeclarationMixin(AnalyzerBase):
    """Declares what a module defines and imports, so that the order of its definitions does not matter."""

    @staticmethod
    def _decorated_declaration(node: ASTNode) -> ASTNode:
        while node.type == ASTType.DECORATOR and node.children:
            node = node.children[0]
        return node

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
                    else self._annotation_type(param.value, param.type_name, type_place(param, node))
                    for param in node.value.params
                )
            finally:
                self._c_callback_parameter = False
            returns = (
                self._type_from_ast(node.value.return_type_node)
                if node.value.return_type_node is not None
                else self._annotation_type(
                    node.value.return_type, node.value.return_type_name, type_place(node.value, node)
                )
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
                for name, source in PredeclarationMixin._destructuring_sources(child, item).items()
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
        self._bind_aliases()  # type: ignore[attr-defined]
        for node in self._ast.get("body", []):
            node = self._decorated_declaration(node)
            if node.type == ASTType.CLASS_DECLARATION:
                class_symbol = self.current_scope.lookup(node.value)
                assert isinstance(class_symbol, ClassSymbol)
                self._validate_type_parameter_bound_names(class_symbol, node)
        self._write_alias_bases()  # type: ignore[attr-defined]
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
        self._bind_aliases()  # type: ignore[attr-defined]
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
        self._bind_aliases()  # type: ignore[attr-defined]
        self._write_renamed_bounds()  # type: ignore[attr-defined]
        for node in self._ast.get("body", []):
            if node.type == ASTType.PROTOCOL_DECLARATION:
                symbol = self.current_scope.lookup(node.value.name)
                assert isinstance(symbol, ProtocolSymbol)
                self._validate_type_parameter_bound_names(symbol, node)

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
            placeholders.extend(PredeclarationMixin._numeric_literal_placeholders(node.value))
        for child in node.children:
            if isinstance(child, ASTNode):
                placeholders.extend(PredeclarationMixin._numeric_literal_placeholders(child))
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


__all__ = ["PredeclarationMixin"]
