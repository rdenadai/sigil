"""Shared LLVM code-generation state and validation."""

from __future__ import annotations

from collections.abc import Callable, MutableMapping
from copy import copy

from llvmlite import binding, ir

from src.analyzer.result import AnalysisResult
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ModuleSymbol, qualified_codegen_name
from src.codegen.expressions.effects.cps.flow.normalize.names import name_locals_apart
from src.codegen.expressions.lifetimes import mark_replaced_reads
from src.codegen.expressions.lowering.intrinsics import emit_native_function
from src.analyzer.types import (
    BOOL,
    ArrayType,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    HandleType,
    IteratorType,
    NONE,
    STRING,
    ClassType,
    ClassValueType,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
    PrimitiveType,
    ProtocolType,
    RecordType,
    RangeType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
    UnknownType,
    is_c_pointer,
)
from src.parser.schema import ASTNode, ASTType
from src.codegen.union_typeops import union_member_inline
from src.specialization.base_fields import DisplacedFields, displaced_fields
from src.specialization.discovery import SpecializationDiscovery, class_symbol_by_name, iter_class_symbols
from src.specialization.nodes import walk_nodes


class CodegenError(Exception):
    """Raised when LLVM IR generation fails."""


class _SpecializedNodeTypes(MutableMapping):
    """Read node types with the type parameters of the function being emitted replaced."""

    def __init__(self, generator: CodegenBase, node_types: dict):
        self._generator = generator
        self._node_types = node_types

    def __getitem__(self, key):
        semantic_type = self._node_types[key]
        substitutions = self._generator._type_substitutions
        return self._generator._substitute_type(semantic_type, substitutions) if substitutions else semantic_type

    def __setitem__(self, key, semantic_type) -> None:
        self._node_types[key] = semantic_type

    def __delitem__(self, key) -> None:
        del self._node_types[key]

    def __iter__(self):
        return iter(self._node_types)

    def __len__(self) -> int:
        return len(self._node_types)


class CodegenBase:
    """Own shared generator state and lifecycle operations."""

    def __init__(
        self,
        analysis: AnalysisResult,
        *,
        module_name: str | None = None,
        module_initializers: tuple[str, ...] = (),
        test_mode: bool = False,
        ffi_init: bool = False,
        c_imports: dict[str, FunctionSymbol] | None = None,
        worker_program: bool = False,
    ):
        """Initialize code generation from a successful analysis result.

        In test mode the module's tests become functions and main runs the test selected by its argument;
        otherwise test declarations are left out. With ``ffi_init`` the module defines the run-once initializer
        that C exports call; the root module of a program with exports does. ``c_imports`` maps the wrapper name
        of every C import of the program to its symbol; by default the module knows only its own imports.
        ``worker_program`` is set for every module of a program that imports std.worker.
        """
        if not isinstance(analysis, AnalysisResult):
            raise CodegenError("Codegen requires an AnalysisResult from semantic analysis")
        if analysis.get("diagnostics"):
            raise CodegenError("Cannot generate LLVM IR from a failed semantic analysis")
        self._analysis = copy(analysis)
        node_types = analysis.get("node_types")
        if isinstance(node_types, dict):
            self._analysis["node_types"] = _SpecializedNodeTypes(self, node_types)
        self._ast = dict(analysis)
        self._decorator_chains: dict[int, tuple[ASTNode, ...]] = {}
        self._decorator_declaration_indices: dict[int, int] = {}
        self._decorated_function_slots: dict[str, ir.GlobalVariable] = {}
        self._decorated_function_signatures: dict[str, FunctionType] = {}
        # Source names of decorated functions, for runtime messages, by codegen name.
        self._decorated_function_source_names: dict[str, str] = {}
        self._decorated_class_tokens: dict[str, ir.GlobalVariable] = {}
        self._module_name = module_name
        self._module_initializers = module_initializers
        self._test_mode = test_mode
        self._ffi_init = ffi_init
        self._c_imports = c_imports
        self._worker_program = worker_program
        # The variables of this module, which every worker has for itself.
        self._module_variables: list[tuple[ir.GlobalVariable, SemanticType]] = []
        self._module_initializing = False
        self._synthetic_node_types: dict[int, object] = {}
        self._synthetic_nodes: list[ASTNode] = []
        self._cps_arm_forms: dict[tuple, tuple[ASTNode, list[ASTNode] | None]] = {}
        # Where a failed `try` goes in a function with effects: the LLVM function it runs in, its cleanup and its
        # frame, and the enclosing `catch`, called with the error and the frame.
        self._cps_error_exit: tuple[ir.Function, list[ASTNode] | None, ir.Value | None] | None = None
        # The local that holds the request a handler clause resumes, in the functions of that clause.
        self._cps_request: str | None = None
        self._cps_catch: Callable[[ir.Value, ir.Value | None], None] | None = None
        # The last statement that an eligibility check looked at: the one it rejects, for the error message.
        self._cps_checked_statement: ASTNode | None = None
        self._type_substitutions: dict[str, SemanticType] = {}
        self.module = ir.Module(name="sigil", context=ir.Context())

        binding.initialize_native_target()
        binding.initialize_native_asmprinter()

        self.module.triple = binding.get_default_triple()
        self.module.data_layout = str(binding.Target.from_default_triple().create_target_machine().target_data)
        self._string_constants: dict[str, ir.GlobalVariable] = {}
        # The file, the line and the column of the node that is lowered now, and the positions of the checks before it.
        self._source_place = ("", 0, 0)
        self._trap_places: dict[tuple[str, str, str], ir.PhiInstr] = {}
        self._class_types: dict[str, ir.IdentifiedStructType] = {}
        self._class_source_names: dict[str, str] = {}
        self._class_type_substitutions: dict[str, dict[str, SemanticType]] = {}
        self._class_fields: dict[str, dict[str, int]] = {}
        self._class_field_types: dict[str, dict[str, object]] = {}
        self._class_defaults: dict[str, dict[str, ASTNode]] = {}
        self._record_types: dict[str, ir.IdentifiedStructType] = {}
        self._record_fields: dict[str, dict[str, int]] = {}
        self._record_field_types: dict[str, dict[str, object]] = {}
        self._record_arguments: dict[str, tuple[SemanticType, ...]] = {}
        self._record_defaults: dict[str, dict[str, ASTNode]] = {}
        self._record_box_types: dict[str, ir.IdentifiedStructType] = {}
        self._record_box_vtables: dict[str, ir.GlobalVariable] = {}
        self._vtable_types: dict[str, ir.IdentifiedStructType] = {}
        self._displaced_fields: DisplacedFields = analysis.get("displaced_fields") or displaced_fields(
            symbol for _, symbol in iter_class_symbols(analysis)
        )
        self._vtable_slots: dict[str, dict[str, int]] = {}
        self._vtable_globals: dict[str, ir.GlobalVariable] = {}
        self._class_locals: list[ir.AllocaInstr] = []
        self._option_locals: list[tuple[ir.AllocaInstr, object]] = []
        self._expression_temporaries: list[tuple[ir.Value, SemanticType]] = []
        self._closure_locals: dict[str, ir.AllocaInstr] = {}
        # The local that holds each specialization of a generic local function, and its type, by the declaration's id().
        self._generic_local_names: dict[tuple[int, tuple[object, ...]], tuple[str, FunctionType]] = {}
        self._generic_local_count = 0
        self._active_captures: dict[str, tuple[ir.Value, object, int]] = {}
        self._default_values: dict[str, ir.Value] = {}
        self._row_index: ir.Value | None = None
        self._default_types: dict[str, object] = {}
        self._constructor_owner_index: int | None = None
        self._constructor_inline = False
        self._constructor_executed: set[int] = set()
        self._constructor_values: dict[str | tuple[str, str], ASTNode] = {}
        self._constructor_initialized_fields: set[str] = set()
        self._constructor_inline_exit = None
        self._method_owner_index: int | None = None
        self._lambda_counter = 0
        # True while emitting the body of an async function, where a Task may suspend.
        self._in_task_body = False
        # Join scopes of the `handle` expressions being emitted, with the function that opened each.
        self._task_scopes: list[tuple[ir.Function, ir.Value]] = []
        self._extra_generic_specializations: dict[str, dict[tuple[object, ...], FunctionType]] = {
            name: dict(specializations)
            for name, specializations in analysis.get("module_generic_specializations", {}).items()
        }
        self._generic_specialization_index: dict[str, dict[tuple[object, ...], FunctionType]] | None = None
        self._extra_class_specializations: dict[str, set[tuple[SemanticType, ...]]] = {
            name: set(specializations)
            for name, specializations in analysis.get("module_class_specializations", {}).items()
        }
        self._specializations = SpecializationDiscovery(
            analysis,
            self._ast,
            self._decorator_chains,
            self._extra_generic_specializations,
            self._extra_class_specializations,
        )
        self._extra_record_specializations: dict[str, set[tuple[SemanticType, ...]]] = {
            name: set(specializations)
            for name, specializations in analysis.get("module_record_specializations", {}).items()
        }
        self._type_ops_type: ir.IdentifiedStructType | None = None
        self._type_ops_cache: dict[object, ir.GlobalVariable] = {}
        self._supported_records: set[str] = set()
        self._type_ops_callbacks_cache: dict[object, tuple[ir.Function, ...]] = {}
        self._junction_retype_callbacks: dict[tuple[SemanticType, SemanticType, bool], ir.Function] = {}
        self._complex_type = self.module.context.get_identified_type("sigil.complex")
        if self._complex_type.is_opaque:
            self._complex_type.set_body(ir.DoubleType(), ir.DoubleType())
        self._range_type = self.module.context.get_identified_type("sigil.range")
        if self._range_type.is_opaque:
            self._range_type.set_body(ir.IntType(32), ir.IntType(32), ir.IntType(32), ir.IntType(8))
        self._range64_type = self.module.context.get_identified_type("sigil.range64")
        if self._range64_type.is_opaque:
            self._range64_type.set_body(ir.IntType(64), ir.IntType(64), ir.IntType(64), ir.IntType(8))

    @staticmethod
    def _error(message: str) -> CodegenError:
        return CodegenError(message)

    def generate(self) -> str:
        """Return LLVM IR after validating semantic metadata."""
        body = []
        tests = []
        for node in self._ast.get("body", []):
            if node.type == ASTType.TEST_DECLARATION:
                if self._test_mode:
                    tests.append(node.children[0])
                    # The functions behind its explicit generators follow the test.
                    body.extend(node.children)
                continue
            decorators = []
            declaration = node
            while declaration.type == ASTType.DECORATOR:
                decorators.append(declaration.value)
                declaration = declaration.children[0]
            if decorators:
                self._decorator_chains[id(declaration)] = tuple(decorators)
                self._decorator_declaration_indices[id(declaration)] = len(self._decorator_declaration_indices)
            body.append(declaration)
        self._ast["body"] = body
        name_locals_apart(
            body,
            self._analysis["symbols"],
            self._narrows_junction,  # type: ignore[attr-defined]
            has_local_defaults=getattr(self._analysis, "has_local_defaults", False),
        )
        self._generic_specialization_index = None
        self._effect_function_sources = {
            node.value.name: node for node in body if node.type == ASTType.FUNCTION_DECLARATION
        }
        self._effect_reaching_perform = None
        self._cps_rewrite_effect_surface(body)  # type: ignore[attr-defined]
        mark_replaced_reads(body, self._analysis)
        for declaration in body:
            if declaration.type != ASTType.CLASS_DECLARATION or id(declaration) not in self._decorator_chains:
                continue
            symbol = self._analysis["symbols"][str(declaration.value)]
            class_arguments = self._class_specializations(str(declaration.value)) if symbol.type_parameters else [()]
            for arguments in class_arguments:
                name = (
                    self._specialized_class_name(
                        getattr(symbol, "codegen_name", None) or str(declaration.value), arguments
                    )
                    if arguments
                    else getattr(symbol, "codegen_name", None) or str(declaration.value)
                )
                token = ir.GlobalVariable(self.module, ir.IntType(8), name=f"sigil.class_value.{name}")
                token.initializer = ir.Constant(ir.IntType(8), 0)
                self._decorated_class_tokens[name] = token
        self._validate_types()
        self._declare_class_types()
        self._declare_record_types()
        self._declare_protocol_types()
        for symbol in self._analysis.get("native_functions", ()):
            if not symbol.type_parameters:  # Every call of a generic native is lowered in place.
                emit_native_function(self, symbol)
        self._collect_generic_method_specializations()
        for node in self._ast.get("body", []):
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            symbol = self._analysis["symbols"].get(node.value)
            if not getattr(symbol, "type_parameters", ()):
                self._declare_class_layout(node)  # type: ignore[attr-defined]
                continue
            class_type_arguments: list[tuple[SemanticType, ...]] = self._class_specializations(node.value)
            for type_arguments in class_type_arguments:
                self._declare_class_layout(node, type_arguments)  # type: ignore[attr-defined]
        local_class_names = {
            getattr(self._analysis["symbols"].get(node.value), "codegen_name", None) or str(node.value)
            for node in self._ast.get("body", [])
            if node.type == ASTType.CLASS_DECLARATION
        }
        for alias, symbol in self._analysis_class_symbols():
            class_name = symbol.codegen_name or symbol.name
            if class_name not in local_class_names:
                imported_type_arguments: list[tuple[SemanticType, ...]] = (
                    self._class_specializations(alias) if symbol.type_parameters else [()]
                )
                for type_arguments in imported_type_arguments:
                    self._declare_imported_class_layout(alias, symbol, type_arguments)  # type: ignore[attr-defined]
        if self._module_name is not None:
            self._declare_module_globals()
        function_specializations = None
        for node in self._ast.get("body", []):
            if node.type != ASTType.FUNCTION_DECLARATION:
                continue
            declaration = node.value
            symbol = self._analysis["symbols"].get(declaration.name)
            function_name = getattr(symbol, "codegen_name", None) or declaration.name
            if not getattr(symbol, "type_parameters", ()):
                continue
            if function_specializations is None:
                function_specializations = self._all_generic_function_specializations()
            for function_arguments, signature in function_specializations.get(declaration.name, {}).items():
                specialized_name = self._specialized_function_name(function_name, function_arguments)
                if specialized_name not in self.module.globals:
                    ir.Function(self.module, self._callable_function_type(signature), name=specialized_name)
                if id(node) in self._decorator_chains:
                    callable_type = self._callable_value_type(signature)
                    slot = ir.GlobalVariable(self.module, callable_type, name=f"{specialized_name}.decorated")
                    slot.initializer = ir.Constant(callable_type, None)
                    self._module_variables.append((slot, signature))
                    self._decorated_function_slots[specialized_name] = slot
                    self._decorated_function_signatures[specialized_name] = signature
                    self._decorated_function_source_names[specialized_name] = self._specialized_function_name(
                        declaration.name, function_arguments
                    )
        for node in self._ast.get("body", []):
            if node.type != ASTType.FUNCTION_DECLARATION:
                continue
            declaration = node.value
            symbol = self._analysis["symbols"].get(declaration.name)
            function_name = getattr(symbol, "codegen_name", None) or declaration.name
            if (
                symbol is not None
                and not getattr(symbol, "type_parameters", ())
                and function_name not in self.module.globals
            ):
                ir.Function(self.module, self._callable_function_type(symbol.type), name=function_name)
            if symbol is not None and not getattr(symbol, "type_parameters", ()) and id(node) in self._decorator_chains:
                callable_type = self._callable_value_type(symbol.type)
                slot = ir.GlobalVariable(self.module, callable_type, name=f"{function_name}.decorated")
                slot.initializer = ir.Constant(callable_type, None)
                self._module_variables.append((slot, symbol.type))
                self._decorated_function_slots[function_name] = slot
                self._decorated_function_signatures[function_name] = symbol.type
                self._decorated_function_source_names[function_name] = declaration.name
        self._emit_record_protocol_witnesses()
        self._declare_protocol_witnesses()  # type: ignore[attr-defined]
        self._emit_classes()  # type: ignore[attr-defined]
        for node in self._ast.get("body", []):
            if node.type == ASTType.CLASS_DECLARATION:
                symbol = self._analysis["symbols"].get(node.value)
                if getattr(symbol, "is_abstract", False):
                    continue
                type_parameters = getattr(symbol, "type_parameters", ())
                class_name = getattr(symbol, "codegen_name", None) or str(node.value)
                if not type_parameters:
                    self._emit_vtable(class_name)
                    continue
                class_specializations = self._class_specializations(node.value)
                for type_arguments in class_specializations:
                    self._emit_vtable(self._specialized_class_name(class_name, type_arguments))
        self._emit_protocol_witnesses()
        function_specializations = None
        for node in self._ast.get("body", []):
            if node.type == ASTType.FUNCTION_DECLARATION:
                declaration = node.value
                symbol = self._analysis["symbols"].get(declaration.name)
                original_signature = node.metadata.get("original_signature") or getattr(symbol, "type", None)
                type_parameters = getattr(symbol, "type_parameters", ())
                if (
                    isinstance(original_signature, FunctionType)
                    and bool(original_signature.effects - {"Blocking"})
                    and (self._function_has_perform(node) or self._function_has_indirect_effect(node))
                ):
                    function_name = getattr(symbol, "codegen_name", None) or declaration.name
                    if type_parameters:
                        previous = self._type_substitutions
                        try:
                            for arguments, signature in self._generic_function_specializations(
                                declaration.name
                            ).items():
                                self._type_substitutions = dict(zip(type_parameters, arguments, strict=True))
                                specialized_name = self._specialized_function_name(function_name, arguments)
                                if id(node) in self._decorator_chains:
                                    specialized_name = f"{specialized_name}.__decorated_original"
                                self._emit_effect_trap(node, specialized_name, signature)
                        finally:
                            self._type_substitutions = previous
                    else:
                        target_name = (
                            f"{function_name}.__decorated_original"
                            if id(node) in self._decorator_chains
                            else function_name
                        )
                        self._emit_effect_trap(node, target_name, original_signature)
                    continue
                function_name = getattr(symbol, "codegen_name", None) or declaration.name
                type_parameters = getattr(symbol, "type_parameters", ())
                if not type_parameters:
                    target_name = (
                        f"{function_name}.__decorated_original" if id(node) in self._decorator_chains else function_name
                    )
                    self._emit_function(node, original_signature, function_name=target_name)
                    continue
                if function_specializations is None:
                    function_specializations = self._all_generic_function_specializations()
                for function_type_arguments, signature in function_specializations.get(declaration.name, {}).items():
                    specialized_name = self._specialized_function_name(function_name, function_type_arguments)
                    target_name = (
                        f"{specialized_name}.__decorated_original"
                        if id(node) in self._decorator_chains
                        else specialized_name
                    )
                    function = self.module.globals.get(target_name)
                    if not isinstance(function, ir.Function) or not function.blocks:
                        self._emit_function(
                            node,
                            signature,
                            target_name,
                            dict(zip(type_parameters, function_type_arguments, strict=True)),
                        )
        if self._decorated_function_slots:
            self._emit_decorator_dispatchers()
        if self._module_name is not None:
            for node in self._ast.get("body", []):
                if id(node) in self._decorator_chains:
                    self._emit_decorator_initializer_function(node)
        elif self._decorator_chains:
            self._emit_decorator_initializer_function()
        if self._module_name is not None:
            self._emit_module_initializer()  # type: ignore[attr-defined]
        main = next((node for node in self._ast.get("body", []) if node.type == ASTType.MAIN_DECLARATION), None)
        if self._test_mode:
            self._emit_test_main(tests)  # type: ignore[attr-defined]
        elif main is not None:
            self._emit_main(main)
        self._emit_c_exports()  # type: ignore[attr-defined]
        self._emit_c_import_wrappers()  # type: ignore[attr-defined]
        if self._worker_program:
            self._emit_worker_module()  # type: ignore[attr-defined]
        self._move_stack_slots_to_entry()
        return str(self.module)

    @property
    def variable_names(self) -> list[str]:
        """The LLVM names of the variables of this module."""
        return [slot.name for slot, _ in self._module_variables]

    def _move_stack_slots_to_entry(self) -> None:
        """Reserve each stack slot once per call.

        A slot outside the entry block takes new stack on every loop iteration.
        """
        for function in self.module.functions:
            slots = []
            for block in function.blocks[1:]:
                found = [item for item in block.instructions if isinstance(item, ir.AllocaInstr) and not item.operands]
                if found:
                    slots.extend(found)
                    moved = set(map(id, found))
                    block.instructions[:] = [item for item in block.instructions if id(item) not in moved]
            if slots:
                instructions = function.entry_basic_block.instructions
                # The address sanitizer moves the store of an argument before the zero that the slot got first.
                instructions[:] = [
                    item
                    for item, following in zip(instructions, [*instructions[1:], None])
                    if not (
                        isinstance(item, ir.StoreInstr)
                        and isinstance(following, ir.StoreInstr)
                        and item.operands[1] is following.operands[1]
                    )
                ]
                instructions[:0] = slots

    def _declare_module_globals(self) -> None:
        for node in self._ast.get("body", []):
            if node.type == ASTType.DESTRUCTURING_DECLARATION:
                for name in node.metadata["destructuring_names"]:
                    symbol = self._analysis["symbols"][name]
                    llvm_type = self._result_payload_llvm_type(symbol.type)
                    global_value = ir.GlobalVariable(self.module, llvm_type, name=symbol.codegen_name)
                    global_value.initializer = ir.Constant(llvm_type, None)
                    self._module_variables.append((global_value, symbol.type))
                continue
            if node.type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                continue
            declaration = node.value
            symbol = self._analysis["symbols"].get(declaration.name)
            codegen_name = getattr(symbol, "codegen_name", None)
            if codegen_name is None:
                continue
            semantic_type = self._analysis["node_types"][id(node)]
            length = len(node.children[0].children) if node.children[0].type == ASTType.ARRAY_LITERAL else None
            llvm_type = (
                self._result_payload_llvm_type(semantic_type)
                if semantic_type == NONE
                else self._llvm_type(semantic_type, length=length)
            )
            global_value = ir.GlobalVariable(self.module, llvm_type, name=codegen_name)
            global_value.initializer = ir.Constant(llvm_type, None)
            self._module_variables.append((global_value, semantic_type))

    def _analysis_class_symbols(self):
        return iter_class_symbols(self._analysis)

    def _symbol_by_codegen_name(self, codegen_name: str):
        record = self._analysis.get("module_record_symbols", {}).get(codegen_name)
        if record is not None:
            return record
        pending = [
            *self._analysis["symbols"].values(),
            *self._analysis.get("module_class_symbols", {}).values(),
        ]
        seen: set[int] = set()
        while pending:
            symbol = pending.pop()
            if id(symbol) in seen:
                continue
            seen.add(id(symbol))
            if getattr(symbol, "codegen_name", None) == codegen_name:
                return symbol
            if isinstance(symbol, ModuleSymbol):
                pending.extend(symbol.members.values())
                pending.extend(symbol.codegen_symbols.values())
            elif isinstance(symbol, ClassSymbol):
                pending.extend(symbol.base_symbols.values())
        return None

    def _class_symbol_by_name(self, name: str):
        return class_symbol_by_name(self._analysis, name)

    def _declare_class_types(self) -> None:
        """Create opaque class handles before lowering fields, including recursive fields."""
        for node in self._ast.get("body", []):
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            symbol = self._analysis["symbols"].get(node.value)
            local_type_specializations: list[tuple[SemanticType, ...]] = [()]
            if getattr(symbol, "type_parameters", ()):
                local_type_specializations = self._class_specializations(node.value)
            for arguments in local_type_specializations:
                base_name = getattr(symbol, "codegen_name", None) or str(node.value)
                name = self._specialized_class_name(base_name, arguments) if arguments else base_name
                self._class_types.setdefault(name, self.module.context.get_identified_type(f"sigil.class.{name}"))
                self._class_source_names[name] = str(node.value)
                self._class_type_substitutions[name] = dict(zip(getattr(symbol, "type_parameters", ()), arguments))
        for alias, symbol in self._analysis_class_symbols():
            base_name = symbol.codegen_name or symbol.name
            self._class_source_names.setdefault(base_name, symbol.name)
            imported_type_specializations: list[tuple[SemanticType, ...]] = (
                self._class_specializations(alias) if symbol.type_parameters else [()]
            )
            for arguments in imported_type_specializations:
                name = self._specialized_class_name(base_name, arguments) if arguments else base_name
                self._class_types.setdefault(name, self.module.context.get_identified_type(f"sigil.class.{name}"))
                self._class_source_names.setdefault(name, symbol.name)
                self._class_type_substitutions[name] = dict(zip(symbol.type_parameters, arguments))

    def _class_specializations(self, class_name: str) -> list[tuple[SemanticType, ...]]:
        found = self._specializations.class_specializations(class_name)
        if class_name in self._specializations.generic_body_classes and self._generic_specialization_index is None:
            # A generic body builds this class: walking the function specializations adds its layouts.
            self._all_generic_function_specializations()
            found = self._specializations.class_specializations(class_name)
        return found

    def _generic_function_specializations(self, function_name: str) -> dict[tuple[object, ...], FunctionType]:
        return self._all_generic_function_specializations().get(function_name, {})

    def _all_generic_function_specializations(self) -> dict[str, dict[tuple[object, ...], FunctionType]]:
        if self._generic_specialization_index is None:
            self._generic_specialization_index = self._specializations.collect_generic_function_specializations()
        return self._generic_specialization_index

    def _keep_synthetic_node(self, node: ASTNode) -> int:
        """Return the id() key for a node typed during codegen, keeping it alive so the id is never reused."""
        self._synthetic_nodes.append(node)
        return id(node)

    def _register_generic_specialization(
        self, name: str, arguments: tuple[object, ...], signature: FunctionType
    ) -> None:
        self._extra_generic_specializations.setdefault(name, {})[arguments] = signature
        self._generic_specialization_index = None

    def _module_symbol_name(self, name: str) -> str:
        """Prefix a generated global with the module, so that two linked modules cannot both define it."""
        return qualified_codegen_name(self._module_name, name)

    @staticmethod
    def _specialized_function_name(function_name: str, type_arguments: tuple[object, ...]) -> str:
        """Return a stable LLVM name for one generic function specialization."""
        suffix = ".".join(CodegenBase._mangle_type_argument(argument) for argument in type_arguments)
        return f"{function_name}.{suffix}"

    @staticmethod
    def _mangle_type_argument(argument: object) -> str:
        text = str(argument)
        if isinstance(argument, PrimitiveType):
            return text
        escaped = text.replace("[", "_b").replace("]", "_e").replace(", ", "_c").replace(" ", "_s")
        return f"{type(argument).__name__[:1]}{len(text)}_{escaped}"

    @staticmethod
    def _specialized_class_name(class_name: str, type_arguments: tuple[object, ...]) -> str:
        """Return a stable LLVM name for one generic class specialization."""
        suffix = ".".join(CodegenBase._mangle_type_argument(argument) for argument in type_arguments)
        return f"{class_name}.{suffix}"

    def _validate_types(self) -> None:
        node_types = self._analysis.get("node_types")
        if not isinstance(node_types, MutableMapping):
            raise CodegenError("AnalysisResult is missing node type metadata")
        if any(self._has_unknown(semantic_type) for semantic_type in node_types.values()):
            raise CodegenError("Unknown semantic type in analysis metadata")
        skipped_nodes = {
            id(child)
            for declaration in self._ast.get("body", [])
            if declaration.type == ASTType.CLASS_DECLARATION
            for member in declaration.children
            if member.type == ASTType.CLASS_METHOD and member.value.is_abstract
            for child in member.children
        }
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
                    ASTType.CHAR_LITERAL,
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
                and id(node) not in skipped_nodes
            ):
                raise CodegenError(f"Missing semantic type for {node.type.value}")
            semantic_type = node_types.get(id(node))
            if isinstance(semantic_type, UnknownType):
                raise CodegenError(f"Unknown semantic type for {node.type.value}")

    _nodes = staticmethod(walk_nodes)

    def _has_unknown(self, semantic_type: object) -> bool:
        if isinstance(semantic_type, UnknownType):
            return True
        for attribute in (
            "inner",
            "success",
            "error",
            "element",
            "key",
            "value",
            "instance",
            "members",
            "elements",
        ):
            nested = getattr(semantic_type, attribute, None)
            if isinstance(nested, tuple) and any(self._has_unknown(item) for item in nested):
                return True
            if nested is not None and self._has_unknown(nested):
                return True
        return False

    def _has_type_parameter(self, semantic_type: object) -> bool:
        if isinstance(semantic_type, TypeParameterType):
            return True
        if isinstance(semantic_type, (tuple, list)):
            return any(self._has_type_parameter(item) for item in semantic_type)
        for attribute in (
            "inner",
            "success",
            "error",
            "element",
            "key",
            "value",
            "members",
            "elements",
            "arguments",
            "parameters",
            "returns",
            "result",
        ):
            nested = getattr(semantic_type, attribute, None)
            if isinstance(nested, tuple) and any(self._has_type_parameter(item) for item in nested):
                return True
            if nested is not None and self._has_type_parameter(nested):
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
        if semantic_type == BYTE:
            return ir.IntType(8)
        if semantic_type == CHAR:
            return ir.IntType(32)
        if semantic_type == INT8:
            return ir.IntType(8)
        if semantic_type == INT64:
            return ir.IntType(64)
        if semantic_type == NONE:
            return ir.VoidType()
        if semantic_type == STRING or is_c_pointer(semantic_type):
            return ir.IntType(8).as_pointer()
        if semantic_type == COMPLEX:
            return self._complex_type.as_pointer()
        if isinstance(semantic_type, RangeType):
            return (self._range64_type if semantic_type.element == INT64 else self._range_type).as_pointer()
        if isinstance(semantic_type, (IteratorType, HandleType)):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, ProtocolType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ProtocolType)
        ):
            return self._protocol_llvm_type(semantic_type)
        if isinstance(semantic_type, ClassType):
            class_type = self._class_types.get(semantic_type.name)
            if class_type is None:
                class_type = self.module.context.get_identified_type(f"sigil.class.{semantic_type.name}")
                self._class_types[semantic_type.name] = class_type
            return class_type.as_pointer()
        if isinstance(semantic_type, ClassValueType):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, RecordType):
            return self._record_llvm_type(semantic_type)
        if isinstance(semantic_type, GenericType):
            if isinstance(semantic_type.base, RecordType):
                return self._record_llvm_type(semantic_type)
            return self._llvm_type(
                ClassType(self._specialized_class_name(semantic_type.base.name, semantic_type.arguments))
            )
        if isinstance(semantic_type, FunctionType):
            return self._callable_value_type(semantic_type)
        if isinstance(semantic_type, ArrayType):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, TupleType):
            if semantic_type.variadic:
                return ir.IntType(8).as_pointer()
            return ir.LiteralStructType(
                [self._result_payload_llvm_type(element) for element in semantic_type.elements] or [ir.IntType(8)]
            )
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("list["):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("set["):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, MapType):
            return ir.IntType(8).as_pointer()
        if isinstance(semantic_type, OptionType):
            return ir.LiteralStructType([ir.IntType(1), self._result_payload_llvm_type(semantic_type.inner)])
        if isinstance(semantic_type, ResultType):
            success = self._result_payload_llvm_type(semantic_type.success)
            error = self._result_payload_llvm_type(semantic_type.error)
            return ir.LiteralStructType([ir.IntType(8), success, error])
        if isinstance(semantic_type, UnionType):
            inline = [
                self._union_inline_llvm_type(member)  # type: ignore[attr-defined]
                for member in semantic_type.members
                if union_member_inline(member)
            ]
            return ir.LiteralStructType([ir.IntType(8), ir.IntType(64), *inline])
        raise CodegenError(f"Unsupported LLVM type: {semantic_type}")

    def _result_payload_llvm_type(self, semantic_type: object) -> ir.Type:
        return ir.IntType(8) if semantic_type == NONE else self._llvm_type(semantic_type)

    def _callable_function_type(self, signature: FunctionType) -> ir.FunctionType:
        """Return callable code-pointer type, including its environment argument."""
        return ir.FunctionType(
            self._effect_outcome_type(signature.returns)
            if signature.effects - {"Blocking"}
            else self._llvm_type(signature.returns),
            [
                ir.IntType(8).as_pointer(),
                *[self._result_payload_llvm_type(parameter) for parameter in signature.parameters],
            ],
        )

    def _callable_value_type(self, signature: FunctionType) -> ir.LiteralStructType:
        """Return the uniform first-class callable pair type."""
        return ir.LiteralStructType([self._callable_function_type(signature).as_pointer(), ir.IntType(8).as_pointer()])

    @staticmethod
    def _null_environment() -> ir.Constant:
        return ir.Constant(ir.IntType(8).as_pointer(), None)
