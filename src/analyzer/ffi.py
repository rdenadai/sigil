"""Semantic rules for the C foreign function interface: `extern 'C'` imports and exports.

The boundary only carries values whose C layout is fixed: scalars, opaque
`ptr[T]` and borrowed `cstring` pointers. A `string` argument of an import is
copied to a temporary NUL-terminated C string for the call. Every other managed
value is rejected.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from src.analyzer.c_symbols import COMPILER_C_FUNCTIONS, RESERVED_C_SYMBOLS, is_reserved_c_name
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import CFunction, ClassSymbol, FunctionSymbol, RecordSymbol
from src.analyzer.types import (
    BOOL,
    BYTE,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    CFunctionPointerType,
    CRecordType,
    CollectionType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    MatrixType,
    OptionType,
    PointerType,
    ResultType,
    SemanticType,
    TaskType,
    TupleType,
    UnionType,
    UnknownType,
    is_c_pointer,
    JSON_NAME,
)
from src.parser.schema import ASTNode, ASTType
from src.specialization.nodes import walk_nodes

MATRIX_C_HELP = "A matrix has no C layout yet: pass its elements one by one, or copy them into memory that C owns"

C_SCALARS = (BOOL, BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64)
_C_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Extra arguments of a variadic call, after the C default argument promotions.
VARIADIC_TYPES = (INT32, INT64, FLOAT64, STRING)


def is_c_value(semantic_type: SemanticType) -> bool:
    """Report whether a value crosses the C boundary unchanged."""
    return semantic_type in C_SCALARS or is_c_pointer(semantic_type)


def c_type_key(semantic_type: SemanticType) -> str:
    """Name the LLVM type of a boundary value; every pointer is the same C `void *`."""
    if semantic_type == STRING or is_c_pointer(semantic_type):
        return "pointer"
    if semantic_type == NONE:
        return "void"
    keys: dict[SemanticType, str] = {
        BOOL: "i1",
        BYTE: "i8",
        INT8: "i8",
        INT32: "i32",
        INT64: "i64",
        FLOAT32: "f32",
        FLOAT64: "f64",
    }
    return keys.get(semantic_type, str(semantic_type))


def is_c_memory(semantic_type: SemanticType) -> bool:
    """Report whether a value of this type can be read from or written to C memory."""
    return is_c_value(semantic_type) or isinstance(semantic_type, CRecordType)


def contains_c_pointer(semantic_type: SemanticType) -> bool:
    if is_c_pointer(semantic_type):
        return True
    if isinstance(semantic_type, CRecordType):
        # A C struct may hold pointers, so the struct follows the rule for C pointers.
        return any(contains_c_pointer(field.type) for field in semantic_type.fields.values())
    return any(contains_c_pointer(member) for member in _members(semantic_type))


def _members(semantic_type: SemanticType) -> tuple[SemanticType, ...]:
    """Types stored inside a value; a callable stores none, so its signature may use pointers."""
    if isinstance(semantic_type, (ArrayType, CollectionType)):
        return (semantic_type.element,)
    if isinstance(semantic_type, MapType):
        return (semantic_type.key, semantic_type.value)
    if isinstance(semantic_type, (OptionType, IteratorType)):
        if semantic_type.name == JSON_NAME:
            return ()
        return (semantic_type.inner if isinstance(semantic_type, OptionType) else semantic_type.element,)
    if isinstance(semantic_type, ResultType):
        return (semantic_type.success, semantic_type.error)
    if isinstance(semantic_type, TupleType):
        return semantic_type.elements
    if isinstance(semantic_type, (UnionType, JunctionType)):
        return semantic_type.members
    if isinstance(semantic_type, GenericType):
        return semantic_type.arguments
    if isinstance(semantic_type, TaskType):
        return (semantic_type.result,)
    return ()


def _nested_c_callback(semantic_type: SemanticType) -> bool:
    """Find a cfn type below the top of a parameter type, where C could not receive a callback."""
    if isinstance(semantic_type, CFunctionPointerType):
        inner = (*semantic_type.signature.parameters, semantic_type.signature.returns)
    elif isinstance(semantic_type, PointerType):
        inner = (semantic_type.target,)
    else:
        inner = _members(semantic_type)
    return any(isinstance(member, CFunctionPointerType) or _nested_c_callback(member) for member in inner)


class ForeignFunctionAnalyzerMixin:
    """Validate extern declarations, C exports, variadic calls and where C pointers may live."""

    def _visit_ExternDeclaration(self: Any, node: ASTNode) -> None:
        """The declaration is checked when it is predeclared; it has no body."""

    def _declare_c_function(self: Any, node: ASTNode, symbol: FunctionSymbol, *, decorated: bool) -> None:
        """Attach the C side to a predeclared function, or record why the declaration is invalid."""
        try:
            symbol.c_function = self._c_function(node, symbol, decorated=decorated)
        except SemanticError as error:
            self.diagnostics.append(error)

    def _c_function(self: Any, node: ASTNode, symbol: FunctionSymbol, *, decorated: bool) -> CFunction:
        declaration = node.value
        export = node.type != ASTType.EXTERN_DECLARATION
        variadic = bool(node.metadata.get("extern_variadic"))
        kind = "C export" if export else "extern"
        abi = node.metadata["extern_abi"]
        if abi != "C":
            self._raise_error(f"Unsupported ABI '{abi}'; only 'C' is supported", node, code="E0332")
        name = node.metadata.get("c_name", declaration.name)
        if not _C_IDENTIFIER.fullmatch(name):
            self._raise_error(
                f"C name '{name}' of {kind} '{declaration.name}' is not a C identifier", node, code="E0332"
            )
        if "main" in {name, declaration.name} or name.startswith("sigil_"):
            self._raise_error(
                f"{kind} '{name}' uses a name reserved for the program entry point and runtime",
                node,
                code="E0332",
            )
        if export and is_reserved_c_name(name):
            self._raise_error(
                f"C export '{name}' is a C or C++ keyword or reserved name",
                node,
                code="E0332",
                help="A C header cannot declare this name; give the export another C name with as '...'",
            )
        if declaration.type_parameters:
            self._raise_error(f"{kind} '{declaration.name}' cannot be generic", node, code="E0332")
        if decorated:
            self._raise_error(f"{kind} '{declaration.name}' cannot be decorated", node, code="E0332")
        if any(param.default is not None for param in declaration.params):
            self._raise_error(f"{kind} '{declaration.name}' cannot have default arguments", node, code="E0332")
        if export and variadic:
            self._raise_error(f"C export '{declaration.name}' cannot be variadic", node, code="E0332")
        signature = symbol.type
        assert isinstance(signature, FunctionType)
        for param, parameter in zip(declaration.params, signature.parameters, strict=True):
            if isinstance(parameter, CFunctionPointerType):
                self._check_c_callback_type(parameter, param.name, node)
            if _nested_c_callback(parameter):
                self._raise_error(
                    f"Parameter '{param.name}' nests a cfn type; a C callback must be a parameter type itself",
                    node,
                    code="E0350",
                )
            if not (is_c_value(parameter) or parameter == STRING and not export):
                self._raise_error(
                    f"Parameter '{param.name}' of type {parameter} cannot cross the C boundary",
                    node,
                    TypeMismatchError,
                    code="E0333",
                    help=MATRIX_C_HELP
                    if isinstance(parameter, MatrixType)
                    else "Use a C scalar, ptr[T] or cstring"
                    + ("" if export else ", or string for a C string argument"),
                )
        if not (is_c_value(signature.returns) or signature.returns == NONE):
            self._raise_error(
                f"Return type {signature.returns} cannot cross the C boundary",
                node,
                TypeMismatchError,
                code="E0333",
                help=MATRIX_C_HELP
                if isinstance(signature.returns, MatrixType)
                else "Return a C scalar, ptr[T], cstring or None; convert a cstring with string(...)",
            )
        if not export and STRING in signature.parameters and is_c_pointer(signature.returns):
            # The temporary C string is freed when the call returns, so a pointer into it would dangle.
            self._raise_error(
                f"extern '{declaration.name}' takes a string and returns {signature.returns}, "
                "which may point into the temporary C string freed after the call",
                node,
                TypeMismatchError,
                code="E0333",
                help="Pass a C-owned buffer, a ptr[byte] or cstring that C allocated, instead of string",
            )
        if export and signature.effects:
            self._raise_error(f"C export '{declaration.name}' must be effect-pure", node, code="E0336")
        if not export and signature.effects - {"Blocking"}:
            self._raise_error(f"extern '{declaration.name}' can only declare the Blocking effect", node, code="E0336")
        if export and name in RESERVED_C_SYMBOLS:
            self._raise_error(
                f"C export '{name}' would replace the C library function the program itself uses",
                node,
                code="E0335",
                help="Give the export another name",
            )
        runtime = COMPILER_C_FUNCTIONS.get(name)
        if (
            runtime is not None
            and not export
            and (variadic or (tuple(map(c_type_key, signature.parameters)), c_type_key(signature.returns)) != runtime)
        ):
            parameters, returns = runtime
            self._raise_error(
                f"extern '{name}' conflicts with the declaration the compiler uses",
                node,
                code="E0335",
                note=f"The compiler declares {name}({', '.join(parameters)}) -> {returns}",
            )
        callback = any(isinstance(parameter, CFunctionPointerType) for parameter in signature.parameters)
        return CFunction(name, export=export, variadic=variadic, callback=callback)

    def _check_c_callback_type(self: Any, callback: CFunctionPointerType, name: str, node: ASTNode) -> None:
        signature = callback.signature
        if not all(is_c_value(parameter) for parameter in signature.parameters) or not (
            is_c_value(signature.returns) or signature.returns == NONE
        ):
            self._raise_error(
                f"Parameter '{name}' has type {callback}; a C callback takes and returns C scalars, ptr[T] or cstring",
                node,
                TypeMismatchError,
                code="E0350",
                help="A C callback can also return None",
            )

    def _c_callback_view(self: Any, signature: FunctionType) -> FunctionType:
        """Type each cfn parameter as the Sigil function it receives, so a lambda argument gets its types."""
        return replace(
            signature,
            parameters=tuple(
                parameter.signature if isinstance(parameter, CFunctionPointerType) else parameter
                for parameter in signature.parameters
            ),
        )

    def _check_c_callbacks(self: Any, node: ASTNode, signature: FunctionType) -> None:
        """Check that each callback argument is a function C can call: no captures, no effects, the exact types."""
        names = signature.parameter_names
        for position, argument in enumerate(node.children):
            if argument.type == ASTType.SPREAD_EXPRESSION:
                self._raise_error("A call that passes a C callback cannot spread its arguments", argument, code="E0350")
            named = argument.type == ASTType.NAMED_ARGUMENT
            index = names.index(str(argument.value)) if named and argument.value in names else position
            expected = signature.parameters[index] if index < len(signature.parameters) else None
            if isinstance(expected, CFunctionPointerType):
                self._check_c_callback(argument.children[0] if named else argument, expected)

    def _check_c_callback(self: Any, value: ASTNode, expected: CFunctionPointerType) -> None:
        symbol = self.current_scope.lookup(str(value.value)) if value.type == ASTType.IDENTIFIER else None
        if not (
            isinstance(symbol, FunctionSymbol)
            and not symbol.type_parameters
            and not self._is_local_name(str(value.value))
            or value.type == ASTType.LAMBDA_EXPRESSION
            and not self._lambda_captures(value)
        ):
            self._raise_error(
                "A C callback must name a top-level function or be a lambda that captures nothing",
                value,
                code="E0350",
                help="C calls a plain function pointer, which cannot carry captured values or type arguments",
            )
        function = self._node_type(value)
        if isinstance(function, FunctionType) and isinstance(function.returns, TaskType):
            self._raise_error("A C callback cannot be async", value, code="E0351")
        if isinstance(function, FunctionType) and function.effects:
            self._raise_error(
                f"A C callback must be effect-pure, but it has {', '.join(sorted(function.effects))}",
                value,
                code="E0351",
            )
        if not isinstance(function, FunctionType) or (function.parameters, function.returns) != (
            expected.signature.parameters,
            expected.signature.returns,
        ):
            self._raise_error(
                f"Callback of type {function} does not match {expected}",
                value,
                TypeMismatchError,
                code="E0350",
                help="A C callback has exactly the parameter and return types of its cfn type",
            )
        value.metadata["c_callback"] = (expected, symbol)
        if symbol is not None:
            # A function's effects may be inferred after this call; check them again at the end.
            self._c_callbacks[id(value)] = (value, symbol)

    def _is_local_name(self: Any, name: str) -> bool:
        scope = self.current_scope
        while scope is not None and not scope.contains_local(name):
            scope = scope.enclosing_scope
        return scope is not None and scope.enclosing_scope is not None

    def _lambda_captures(self: Any, node: ASTNode) -> bool:
        """Report whether a lambda reads a local of the function around it, finding names as codegen does.

        Only the lambda's own parameters are excluded, so a nested parameter that shadows a local is
        conservatively a capture.
        """
        parameters = {param.name for param in node.value.params}
        names = {
            str(current.value)
            for current in walk_nodes(node.children)
            if current.type in {ASTType.IDENTIFIER, ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}
        }
        return any(self._is_local_name(name) for name in names - parameters)

    def _variadic_call_signature(self: Any, node: ASTNode, signature: FunctionType) -> FunctionType:
        """Extend a variadic extern's signature with the types of the extra arguments of one call."""
        fixed = len(signature.parameters)
        for argument in node.children:
            if argument.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}:
                self._raise_error("A variadic C call takes positional arguments only", argument, code="E0334")
        extras: list[SemanticType] = []
        for argument in node.children[fixed:]:
            self._safe_visit(argument)
            argument_type = self._node_type(argument)
            literal = (
                argument.children[0] if argument.type == ASTType.UNARY_EXPRESSION and argument.children else argument
            )
            if literal.type == ASTType.FLOAT_LITERAL:
                # C passes a float argument of a variadic call as a double, so a float literal is a float64.
                argument_type = FLOAT64
            if not (
                isinstance(argument_type, UnknownType) or is_c_pointer(argument_type) or argument_type in VARIADIC_TYPES
            ):
                self._raise_error(
                    f"A variadic C argument cannot have type {argument_type}",
                    argument,
                    TypeMismatchError,
                    code="E0334",
                    help="Pass int32, int64, float64, ptr[T], cstring or string; convert others, as in int32(value)",
                )
            if argument_type == STRING and is_c_pointer(signature.returns):
                self._raise_error(
                    f"A string argument cannot be passed to a variadic C call that returns {signature.returns}",
                    argument,
                    TypeMismatchError,
                    code="E0334",
                    help="The result may point into the temporary C string; pass a C-owned buffer instead",
                )
            extras.append(argument_type)
        return replace(
            signature,
            parameters=signature.parameters + tuple(extras),
            parameter_names=signature.parameter_names + tuple(f"...{index}" for index in range(len(extras))),
            defaults=signature.defaults + (None,) * len(extras),
        )

    def _reject_call_only_value(self: Any, symbol: object, node: ASTNode) -> None:
        """A call through a value would show no `unsafe:` block, so only the call of a C function can name it."""
        function = getattr(symbol, "c_function", None)
        if function is not None and not function.export and not node.metadata.get("c_callback_argument"):
            self._raise_error(
                f"C function '{function.symbol}' can only be called directly",
                node,
                code="E0337",
                help="Write a function that calls it in an unsafe: block, and use that function as the value",
            )

    def _check_import_call(self: Any, node: ASTNode, function: CFunction) -> None:
        if not function.export and not self._unsafe_depth:
            self._raise_error(
                f"The call of the C function '{function.symbol}' needs an unsafe: block",
                node,
                code="E0353",
                help="The compiler cannot see what C does with its arguments; mark the call with unsafe:",
            )

    def _reject_c_pointer_type_arguments(
        self: Any, symbol: object, bindings: dict[str, SemanticType], node: ASTNode
    ) -> None:
        """A generic body could store its type argument anywhere, so a C pointer cannot be one."""
        for name in getattr(symbol, "type_parameters", ()):
            argument = bindings.get(name)
            if argument is not None and contains_c_pointer(argument):
                self._raise_error(
                    f"Type argument {name} of '{getattr(symbol, 'name', node.value)}' is {argument}; "
                    "a C pointer cannot be a type argument",
                    node,
                    code="E0338",
                    help="Pass the C pointer to a function that is not generic",
                )

    def _validate_c_boundary(self: Any) -> None:
        """Check C exports once their effects are inferred, and every place a C pointer is stored."""
        for node in self._ast.get("body", []):
            if node.type == ASTType.RECORD_DECLARATION and node.metadata.get("repr_c"):
                self._validate_c_record(node)
        for value, callback in self._c_callbacks.values():
            if callback.type.effects:
                self.diagnostics.append(
                    SemanticError(
                        f"A C callback must be effect-pure, but '{callback.name}' has "
                        f"{', '.join(sorted(callback.type.effects))}",
                        line=value.token.line,
                        column=value.token.column,
                        code="E0351",
                    )
                )
        for name, symbol in self.current_scope.symbols.items():
            function = getattr(symbol, "c_function", None)
            effects: frozenset[str] = getattr(symbol.type, "effects", frozenset())
            if isinstance(symbol, FunctionSymbol) and function is not None and function.export and effects:
                self.diagnostics.append(
                    SemanticError(
                        f"C export '{name}' must be effect-pure, but it has {', '.join(sorted(effects))}",
                        line=symbol.declaration.token.line,
                        column=symbol.declaration.token.column,
                        code="E0336",
                    )
                )
            fields = (
                symbol.fields
                if isinstance(symbol, RecordSymbol)
                else symbol.attributes
                if isinstance(symbol, ClassSymbol)
                else {}
            )
            if isinstance(symbol.type, CRecordType):
                fields = {}
            for field_name, field in fields.items():
                if contains_c_pointer(field.type) and isinstance(symbol.declaration, ASTNode):
                    self._record_c_pointer_error(f"Field '{field_name}' of '{name}'", field.type, symbol.declaration)
        pending = list(self._ast.get("body", []))
        while pending:
            node = pending.pop()
            semantic_type = self.node_types.get(id(node))
            if semantic_type is not None and any(contains_c_pointer(member) for member in _members(semantic_type)):
                # The value's parts hold the same pointer; one error per value is enough.
                self._record_c_pointer_error("A value", semantic_type, node)
                continue
            pending.extend(node.children)

    def _validate_c_record(self: Any, node: ASTNode) -> None:
        """A `@repr(C)` record is a C struct: named fields of C types, which C code declares by these names."""
        symbol = self.current_scope.lookup(node.value)
        problems: list[str] = []
        if not isinstance(symbol, RecordSymbol):
            return
        if symbol.type_parameters:
            problems.append("cannot be generic")
        if not symbol.fields:
            problems.append("needs at least one field")
        if is_reserved_c_name(node.value):
            problems.append("has a name that C reserves")
        for name, field in symbol.fields.items():
            if is_reserved_c_name(name):
                problems.append(f"has field '{name}', a name that C reserves")
            if not (is_c_value(field.type) or isinstance(field.type, CRecordType)):
                problems.append(f"has field '{name}' of type {field.type}, which is not a C type")
        for problem in problems:
            self.diagnostics.append(
                SemanticError(
                    f"@repr(C) record '{node.value}' {problem}",
                    line=node.token.line,
                    column=node.token.column,
                    code="E0352",
                    help="A C struct field is a C scalar, ptr[T], cstring or another @repr(C) record",
                )
            )

    def _visit_unsafe(self: Any, node: ASTNode) -> Any:
        """Analyze a statement written in an `unsafe:` block, where a C pointer may be read, written or moved."""
        self._unsafe_depth += 1
        try:
            visitor = getattr(self, f"_visit_{ASTType(node.type).value}", self.generic_visit)
            return visitor(node)
        finally:
            self._unsafe_depth -= 1

    def _check_pointer_access(self: Any, member: ASTNode, pointer: PointerType) -> None:
        operation = "Pointer arithmetic" if member.value == "offset" else "Dereferencing a C pointer"
        if not self._unsafe_depth:
            self._raise_error(
                f"{operation} ({pointer}.{member.value}) needs an unsafe: block",
                member,
                code="E0353",
                help="The compiler cannot check that the pointer is valid; mark the code with unsafe:",
            )
        if not is_c_memory(pointer.target):
            self._raise_error(
                f"{pointer}.{member.value} needs a C type in memory, but {pointer.target} is not one",
                member,
                TypeMismatchError,
                code="E0354",
                help="Cast the pointer first, as in ptr[byte](pointer)",
            )

    def _c_pointer_constructor(self: Any, node: ASTNode) -> bool:
        """Recognize `ptr[T](...)`, which the parser reads as an index call when T is a type name."""
        receiver = node.metadata.get("junction_callable_receiver_expression")
        if node.value == "__junction_index_call" and receiver is not None:
            base, target = receiver.children
            if base.type != ASTType.IDENTIFIER or base.value != "ptr" or self.current_scope.lookup("ptr") is not None:
                return False
            node.value = "ptr"
            node.metadata = {"type_arguments": (target,)}
            return True
        return (
            node.value == "ptr"
            and "type_arguments" in node.metadata
            and len(node.metadata["type_arguments"]) == 1
            and self.current_scope.lookup("ptr") is None
        )

    def _visit_c_pointer_constructor(self: Any, node: ASTNode) -> ASTNode:
        """`ptr[T]()` is a null pointer; `ptr[T](pointer)` views a C pointer as a pointer to T."""
        (argument_type,) = node.metadata["type_arguments"]
        pointer = PointerType(self._type_from_ast(argument_type))
        node.metadata["c_pointer_constructor"] = True
        if node.children:
            source = node.children[0]
            self._safe_visit(source)
            source_type = self._node_type(source)
            if (
                len(node.children) > 1
                or source.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}
                or not (is_c_pointer(source_type) or isinstance(source_type, UnknownType))
            ):
                self._raise_error(
                    f"{pointer}(...) takes no argument, for a null pointer, or one C pointer to convert",
                    node,
                    TypeMismatchError,
                    code="E0354",
                )
        self._record_type(node, pointer)
        return node

    def _record_c_pointer_error(self: Any, owner: str, semantic_type: SemanticType, node: ASTNode) -> None:
        self.diagnostics.append(
            SemanticError(
                f"{owner} of type {semantic_type} stores a C pointer; ptr[T] and cstring cannot be stored "
                "in collections, Option, Result, tuples, unions, fields or type arguments",
                line=getattr(node.token, "line", None),
                column=getattr(node.token, "column", None),
                code="E0338",
            )
        )


def c_symbol_conflicts(symbols: list[FunctionSymbol]) -> list[tuple[FunctionSymbol, str]]:
    """Find declarations of one C symbol that disagree, across the modules of a program.

    Every import of a C function must declare the same signature, and a program
    exports a symbol at most once and does not also import it. Each conflict
    names the later declaration.
    """
    first: dict[str, FunctionSymbol] = {}
    conflicts = []
    for symbol in symbols:
        function = symbol.c_function
        assert function is not None
        previous = first.setdefault(function.symbol, symbol)
        if previous is symbol:
            continue
        other = previous.c_function
        assert other is not None
        if function.export and other.export:
            conflicts.append((symbol, f"C symbol '{function.symbol}' is exported twice"))
        elif function.export or other.export:
            conflicts.append((symbol, f"C symbol '{function.symbol}' is both exported and imported as an extern"))
        elif (symbol.type, function.variadic) != (previous.type, other.variadic):
            conflicts.append((symbol, f"C symbol '{function.symbol}' is declared with two different signatures"))
    return conflicts


def reached_c_records(semantic_types: tuple[SemanticType, ...]) -> list[CRecordType]:
    """The `@repr(C)` records these types hold or point to, a record held by value before the record holding it."""
    seen: set[int] = set()
    records: list[CRecordType] = []

    def visit(semantic_type: SemanticType) -> None:
        if isinstance(semantic_type, PointerType):
            visit(semantic_type.target)
        if not isinstance(semantic_type, CRecordType) or id(semantic_type) in seen:
            return
        seen.add(id(semantic_type))
        for field in semantic_type.fields.values():
            visit(field.type)
        records.append(semantic_type)

    for semantic_type in semantic_types:
        visit(semantic_type)
    return records


def c_struct_conflicts(exports: list[FunctionSymbol]) -> list[tuple[FunctionSymbol, str]]:
    """Find exports that reach two different `@repr(C)` records with one C name, which the header cannot define."""
    first: dict[str, CRecordType] = {}
    conflicts = []
    for symbol in exports:
        assert isinstance(symbol.type, FunctionType)
        for record in reached_c_records((*symbol.type.parameters, symbol.type.returns)):
            if first.setdefault(record.c_name, record) is not record:
                conflicts.append((symbol, f"C struct '{record.c_name}' names two different @repr(C) records"))
    return conflicts


__all__ = ["ForeignFunctionAnalyzerMixin", "c_struct_conflicts", "c_symbol_conflicts", "reached_c_records"]
