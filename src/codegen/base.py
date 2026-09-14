"""Shared LLVM code-generation state and validation."""

from __future__ import annotations

from llvmlite import binding, ir

from src.analyzer.result import AnalysisResult
from src.analyzer.types import (
    BOOL,
    FLOAT32,
    FLOAT64,
    INT32,
    INT64,
    NONE,
    STRING,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    ResultType,
    UnionType,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType


class CodegenError(Exception):
    """Raised when LLVM IR generation fails."""


class CodegenBase:
    """Own shared generator state and lifecycle operations."""

    def __init__(self, analysis: AnalysisResult):
        """Initialize code generation from a successful analysis result."""
        if not isinstance(analysis, AnalysisResult):
            raise CodegenError("Codegen requires an AnalysisResult from semantic analysis")
        if analysis.get("diagnostics"):
            raise CodegenError("Cannot generate LLVM IR from a failed semantic analysis")
        self._analysis = analysis
        self._ast = analysis
        self.module = ir.Module(name="sigil", context=ir.Context())

        binding.initialize_native_target()
        binding.initialize_native_asmprinter()

        self.module.triple = binding.get_default_triple()
        self._string_constants: dict[str, ir.GlobalVariable] = {}
        self._class_types: dict[str, ir.IdentifiedStructType] = {}
        self._class_fields: dict[str, dict[str, int]] = {}
        self._class_field_types: dict[str, dict[str, object]] = {}
        self._class_defaults: dict[str, dict[str, ASTNode]] = {}
        self._vtable_types: dict[str, ir.IdentifiedStructType] = {}
        self._vtable_slots: dict[str, dict[str, int]] = {}
        self._vtable_globals: dict[str, ir.GlobalVariable] = {}
        self._class_locals: list[ir.AllocaInstr] = []
        self._option_locals: list[tuple[ir.AllocaInstr, object]] = []
        self._closure_locals: dict[str, ir.AllocaInstr] = {}
        self._active_captures: dict[str, tuple[ir.Value, object, int]] = {}
        self._default_values: dict[str, ir.Value] = {}
        self._default_types: dict[str, object] = {}
        self._constructor_owner_index: int | None = None
        self._constructor_inline = False
        self._constructor_executed: set[int] = set()
        self._constructor_values: dict[str, ASTNode] = {}
        self._constructor_initialized_fields: set[str] = set()
        self._constructor_inline_exit = None
        self._method_owner_index: int | None = None
        self._lambda_counter = 0
        self._list_i32_type = self.module.context.get_identified_type("sigil.list.i32")
        if self._list_i32_type.is_opaque:
            self._list_i32_type.set_body(ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.IntType(32).as_pointer())
        self._list_f32_type = self.module.context.get_identified_type("sigil.list.f32")
        if self._list_f32_type.is_opaque:
            self._list_f32_type.set_body(ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.FloatType().as_pointer())
        self._list_i64_type = self.module.context.get_identified_type("sigil.list.i64")
        if self._list_i64_type.is_opaque:
            self._list_i64_type.set_body(ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.IntType(64).as_pointer())
        self._list_f64_type = self.module.context.get_identified_type("sigil.list.f64")
        if self._list_f64_type.is_opaque:
            self._list_f64_type.set_body(ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.DoubleType().as_pointer())
        self._list_bool_type = self.module.context.get_identified_type("sigil.list.bool")
        if self._list_bool_type.is_opaque:
            self._list_bool_type.set_body(ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.IntType(8).as_pointer())
        self._set_i32_type = self.module.context.get_identified_type("sigil.set.i32")
        if self._set_i32_type.is_opaque:
            self._set_i32_type.set_body(ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.IntType(32).as_pointer())
        self._set_f64_type = self.module.context.get_identified_type("sigil.set.f64")
        if self._set_f64_type.is_opaque:
            self._set_f64_type.set_body(ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.DoubleType().as_pointer())
        self._set_bool_type = self.module.context.get_identified_type("sigil.set.bool")
        if self._set_bool_type.is_opaque:
            self._set_bool_type.set_body(ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.IntType(8).as_pointer())
        self._map_string_i32_type = self.module.context.get_identified_type("sigil.map.string.i32")
        if self._map_string_i32_type.is_opaque:
            self._map_string_i32_type.set_body(
                ir.IntType(64),
                ir.IntType(64),
                ir.IntType(64),
                ir.IntType(8).as_pointer().as_pointer(),
                ir.IntType(32).as_pointer(),
            )
        self._map_i32_i32_type = self.module.context.get_identified_type("sigil.map.i32.i32")
        if self._map_i32_i32_type.is_opaque:
            self._map_i32_i32_type.set_body(
                ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.IntType(32).as_pointer(), ir.IntType(32).as_pointer()
            )
        self._map_i64_i64_type = self.module.context.get_identified_type("sigil.map.i64.i64")
        if self._map_i64_i64_type.is_opaque:
            self._map_i64_i64_type.set_body(
                ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.IntType(64).as_pointer(), ir.IntType(64).as_pointer()
            )
        self._map_f64_f64_type = self.module.context.get_identified_type("sigil.map.f64.f64")
        if self._map_f64_f64_type.is_opaque:
            self._map_f64_f64_type.set_body(
                ir.IntType(64),
                ir.IntType(64),
                ir.IntType(64),
                ir.DoubleType().as_pointer(),
                ir.DoubleType().as_pointer(),
            )
        self._map_bool_bool_type = self.module.context.get_identified_type("sigil.map.bool.bool")
        if self._map_bool_bool_type.is_opaque:
            self._map_bool_bool_type.set_body(
                ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()
            )

    @staticmethod
    def _error(message: str) -> CodegenError:
        return CodegenError(message)

    def generate(self) -> str:
        """Return LLVM IR after validating semantic metadata."""
        self._validate_types()
        for node in self._ast.get("body", []):
            if node.type == ASTType.CLASS_DECLARATION:
                symbol = self._analysis["symbols"].get(node.value)
                type_parameters = getattr(symbol, "type_parameters", ())
                if not type_parameters:
                    self._emit_class(node)
                    continue
                class_specializations = {
                    tuple(call.metadata["resolved_type_arguments"])
                    for call in self._nodes(self._ast)
                    if call.type == ASTType.CALL_EXPRESSION
                    and call.value == node.value
                    and "resolved_type_arguments" in call.metadata
                }
                for type_arguments in class_specializations:
                    self._emit_class(node, type_arguments=type_arguments)
        for node in self._ast.get("body", []):
            if node.type == ASTType.CLASS_DECLARATION:
                symbol = self._analysis["symbols"].get(node.value)
                type_parameters = getattr(symbol, "type_parameters", ())
                if not type_parameters:
                    self._emit_vtable(node.value)
                    continue
                class_specializations = {
                    tuple(call.metadata["resolved_type_arguments"])
                    for call in self._nodes(self._ast)
                    if call.type == ASTType.CALL_EXPRESSION
                    and call.value == node.value
                    and "resolved_type_arguments" in call.metadata
                }
                for type_arguments in class_specializations:
                    self._emit_vtable(self._specialized_class_name(node.value, type_arguments))
        for node in self._ast.get("body", []):
            if node.type == ASTType.FUNCTION_DECLARATION:
                declaration = node.value
                symbol = self._analysis["symbols"].get(declaration.name)
                type_parameters = getattr(symbol, "type_parameters", ())
                if not type_parameters:
                    self._emit_function(node)
                    continue
                specializations = {
                    tuple(call.metadata["resolved_type_arguments"]): call.metadata["specialized_signature"]
                    for call in self._nodes(self._ast)
                    if call.type == ASTType.CALL_EXPRESSION
                    and call.value == declaration.name
                    and "resolved_type_arguments" in call.metadata
                    and "specialized_signature" in call.metadata
                }
                for type_arguments, signature in specializations.items():
                    self._emit_function(
                        node, signature, self._specialized_function_name(declaration.name, type_arguments)
                    )
        main = next((node for node in self._ast.get("body", []) if node.type == ASTType.MAIN_DECLARATION), None)
        if main is not None:
            self._emit_main(main)
        return str(self.module)

    @staticmethod
    def _specialized_function_name(function_name: str, type_arguments: tuple[object, ...]) -> str:
        """Return a stable LLVM name for one generic function specialization."""
        suffix = ".".join(
            str(argument).replace("[", "_").replace("]", "").replace(", ", "_") for argument in type_arguments
        )
        return f"{function_name}.{suffix}"

    @staticmethod
    def _specialized_class_name(class_name: str, type_arguments: tuple[object, ...]) -> str:
        """Return a stable LLVM name for one generic class specialization."""
        suffix = ".".join(
            str(argument).replace("[", "_").replace("]", "").replace(", ", "_") for argument in type_arguments
        )
        return f"{class_name}.{suffix}"

    def _validate_types(self) -> None:
        node_types = self._analysis.get("node_types")
        if not isinstance(node_types, dict):
            raise CodegenError("AnalysisResult is missing node type metadata")
        if any(self._has_unknown(semantic_type) for semantic_type in node_types.values()):
            raise CodegenError("Unknown semantic type in analysis metadata")
        for node in self._nodes(self._ast):
            if (
                node.type
                in {
                    ASTType.BINARY_EXPRESSION,
                    ASTType.LOGICAL_EXPRESSION,
                    ASTType.UNARY_EXPRESSION,
                    ASTType.TERNARY_EXPRESSION,
                    ASTType.CALL_EXPRESSION,
                    ASTType.CAST_EXPRESSION,
                    ASTType.IDENTIFIER,
                    ASTType.BOOLEAN_LITERAL,
                    ASTType.BYTE_LITERAL,
                    ASTType.INTEGER_LITERAL,
                    ASTType.FLOAT_LITERAL,
                    ASTType.COMPLEX_LITERAL,
                    ASTType.STRING_LITERAL,
                    ASTType.NONE_LITERAL,
                    ASTType.ELLIPSIS_LITERAL,
                    ASTType.OBJECT_LITERAL,
                    ASTType.CALLABLE_LITERAL,
                }
                and id(node) not in node_types
            ):
                raise CodegenError(f"Missing semantic type for {node.type.value}")
            semantic_type = node_types.get(id(node))
            if isinstance(semantic_type, UnknownType):
                raise CodegenError(f"Unknown semantic type for {node.type.value}")

    def _nodes(self, value: object):
        if isinstance(value, ASTNode):
            yield value
            for child in value.children:
                yield from self._nodes(child)
        elif isinstance(value, dict):
            for child in value.values():
                yield from self._nodes(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                yield from self._nodes(child)

    def _has_unknown(self, semantic_type: object) -> bool:
        if isinstance(semantic_type, UnknownType):
            return True
        for attribute in ("inner", "success", "error", "element", "key", "value", "members", "elements"):
            nested = getattr(semantic_type, attribute, None)
            if isinstance(nested, tuple) and any(self._has_unknown(item) for item in nested):
                return True
            if nested is not None and self._has_unknown(nested):
                return True
        return False

    def _llvm_type(self, semantic_type: object, *, length: int | None = None) -> ir.Type:
        if semantic_type == INT32:
            return ir.IntType(32)
        if semantic_type == FLOAT32:
            return ir.FloatType()
        if semantic_type == FLOAT64:
            return ir.DoubleType()
        if semantic_type == BOOL:
            return ir.IntType(1)
        if semantic_type == INT64:
            return ir.IntType(64)
        if semantic_type == NONE:
            return ir.VoidType()
        if semantic_type == STRING:
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, ClassType):
            class_type = self._class_types.get(semantic_type.name)
            if class_type is None:
                class_type = self.module.context.get_identified_type(f"sigil.class.{semantic_type.name}")
                if class_type.is_opaque:
                    class_type.set_body(ir.IntType(64))
                self._class_types[semantic_type.name] = class_type
            return class_type.as_pointer()
        if isinstance(semantic_type, GenericType):
            return self._llvm_type(
                ClassType(self._specialized_class_name(semantic_type.base.name, semantic_type.arguments))
            )
        if isinstance(semantic_type, FunctionType):
            function_type = ir.FunctionType(
                self._llvm_type(semantic_type.returns),
                [self._llvm_type(parameter) for parameter in semantic_type.parameters],
            )
            return function_type.as_pointer()
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("array["):
            if length is None:
                raise CodegenError("Array length is required for LLVM lowering")
            return ir.ArrayType(self._llvm_type(semantic_type.element), length)
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("list["):
            return self._collection_abi(semantic_type.element, "list")[0].as_pointer()
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("set["):
            return self._collection_abi(semantic_type.element, "set")[0].as_pointer()
        if isinstance(semantic_type, MapType):
            map_types = {
                (STRING, INT32): self._map_string_i32_type,
                (INT32, INT32): self._map_i32_i32_type,
                (INT64, INT64): self._map_i64_i64_type,
                (FLOAT64, FLOAT64): self._map_f64_f64_type,
                (BOOL, BOOL): self._map_bool_bool_type,
            }
            map_type = map_types.get((semantic_type.key, semantic_type.value))
            if map_type is None:
                raise CodegenError("Unsupported primitive map type")
            return map_type.as_pointer()
        if isinstance(semantic_type, OptionType):
            return ir.LiteralStructType([ir.IntType(1), self._llvm_type(semantic_type.inner)])
        if isinstance(semantic_type, ResultType):
            success = self._llvm_type(semantic_type.success)
            error = self._llvm_type(semantic_type.error)
            if success != error:
                raise CodegenError("Result values with different payload types are not lowered yet")
            return ir.LiteralStructType([ir.IntType(1), success])
        if isinstance(semantic_type, UnionType):
            return ir.LiteralStructType([ir.IntType(8), ir.IntType(64)])
        raise CodegenError(f"Unsupported LLVM type: {semantic_type}")
