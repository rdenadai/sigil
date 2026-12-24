"""Shared receiver, argument, lifetime, and result-printing helpers for junction calls."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from llvmlite import ir

from src.analyzer.types import (
    ArrayType,
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    ClassType,
    FLOAT32,
    FLOAT64,
    GenericType,
    INT8,
    INT32,
    INT64,
    JunctionType,
    NONE,
    OptionType,
    PrimitiveType,
    ProtocolType,
    ResultType,
    SemanticType,
    STRING,
    TupleType,
)
from src.parser.schema import ASTNode, ASTType


class JunctionCallSupportCodegenMixin:
    if TYPE_CHECKING:
        _builder: ir.IRBuilder
        _locals: dict[str, ir.Value]
        _local_semantic_types: dict[str, SemanticType]
        _module_symbol_name: Callable[[str], str]

    def _junction_receiver_slot(self, name: str, node: ASTNode | None = None) -> ir.Value | None:
        resolved = node.metadata.get("resolved_receiver_symbol") if node is not None else None
        if resolved is not None:
            global_value = self.module.globals.get(resolved.codegen_name)  # type: ignore[attr-defined]
            if not isinstance(global_value, ir.GlobalVariable):
                global_value = ir.GlobalVariable(
                    self.module,  # type: ignore[attr-defined]
                    self._llvm_type(resolved.type),  # type: ignore[attr-defined]
                    name=resolved.codegen_name,
                )
            return global_value
        if name in self._default_values:  # type: ignore[attr-defined]
            value = self._default_values[name]  # type: ignore[attr-defined]
            slot = self._entry_alloca(value.type, "junction_default_receiver")
            self._builder.store(value, slot)  # type: ignore[has-type]
            return slot
        slot = self._locals.get(name)
        if slot is not None:
            return slot
        capture = getattr(self, "_active_captures", {}).get(name)
        if capture is not None:
            environment, _, capture_index = capture
            return self._builder.gep(
                environment,
                [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), capture_index)],
                inbounds=True,
            )
        symbol = self._analysis["symbols"].get(name)
        codegen_name = getattr(symbol, "codegen_name", None)
        global_value = self.module.globals.get(codegen_name) if codegen_name else None
        if global_value is None and codegen_name and getattr(symbol, "type", None) is not None:
            global_value = ir.GlobalVariable(self.module, self._llvm_type(symbol.type), name=codegen_name)
        return global_value if isinstance(global_value, ir.GlobalVariable) else None

    @staticmethod
    def _junction_member_expression_owned(node: ASTNode) -> bool:
        access = node
        while access.type == ASTType.CLASS_MEMBER_ACCESS:
            metadata = access.metadata
            if metadata.get("junction_member_plan") or metadata.get("junction_scalar_receiver_distributed"):
                return True
            if not access.children:
                break
            access = access.children[0]  # A field of the receiver can hold the junction.
        return False

    def _junction_member_write_result_owned(self, node: ASTNode) -> bool:
        if node.type != ASTType.ASSIGNMENT_EXPRESSION or not node.metadata.get("junction_member_write_plan"):
            return False
        if node.metadata.get("junction_member_write_result_owned"):
            return True
        source = node.children[1]
        if self._junction_member_expression_owned(source):
            return True
        if source.type == ASTType.ASSIGNMENT_EXPRESSION:
            return self._junction_member_write_result_owned(source)
        return source.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}

    def _junction_contains_only_bools(self, semantic_type: JunctionType) -> bool:
        return all(
            self._junction_contains_only_bools(member) if isinstance(member, JunctionType) else member == BOOL
            for member in semantic_type.members
        )

    def _junction_print_callback(self, semantic_type: SemanticType) -> ir.Function | None:
        if isinstance(semantic_type, TupleType) and not semantic_type.variadic:
            printers = [self._junction_print_callback(member) for member in semantic_type.elements]
            if any(printer is None for printer in printers):
                return None
            pointer = ir.IntType(8).as_pointer()
            index = getattr(self, "_junction_tuple_print_index", 0)
            self._junction_tuple_print_index = index + 1
            callback = ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (pointer,)),
                name=self._module_symbol_name(f".sigil.junction.tuple.print.{index}"),
            )
            builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._put_text(builder, "(")  # type: ignore[attr-defined]
            tuple_value = builder.bitcast(callback.args[0], self._llvm_type(semantic_type).as_pointer())
            for member_index, printer in enumerate(printers):
                if member_index:
                    self._put_text(builder, ", ")  # type: ignore[attr-defined]
                member = builder.gep(
                    tuple_value, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), member_index)]
                )
                builder.call(printer, (builder.bitcast(member, pointer),))
            self._put_text(builder, ",)" if len(printers) == 1 else ")")  # type: ignore[attr-defined]
            builder.ret_void()
            return callback
        suffixes = {
            NONE: "none",
            BOOL: "bool",
            BYTE: "byte",
            INT8: "i8",
            INT32: "i32",
            INT64: "i64",
            CHAR: "char",
            FLOAT32: "f32",
            FLOAT64: "f64",
            COMPLEX: "complex",
            STRING: "string",
        }
        suffix = "nested" if isinstance(semantic_type, JunctionType) else suffixes.get(semantic_type)
        if suffix is None:
            return None
        name = f"sigil_junction_print_{suffix}"
        function = self.module.globals.get(name)
        return (
            function
            if isinstance(function, ir.Function)
            else ir.Function(self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name=name)
        )

    def _junction_print_supported(self, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, JunctionType):
            return all(self._junction_print_supported(member) for member in semantic_type.members)
        return self._junction_print_callback(semantic_type) is not None

    def _track_junction_call_temporary(self, node: ASTNode, value, semantic_type, temporaries) -> None:
        managed = isinstance(semantic_type, ArrayType) or self._managed_value_needs_traversal(semantic_type)
        if isinstance(semantic_type, OptionType):
            managed = managed or self._managed_value_needs_traversal(semantic_type.inner)
            managed = managed or self._managed_runtime(semantic_type.inner, "release") is not None
        if not managed and self._managed_runtime(semantic_type, "release") is None:
            return
        if self._junction_expression_is_borrowed(node):
            self._retain_managed(value, semantic_type)
        if managed or self._managed_runtime(semantic_type, "release") is not None:
            temporaries.append((value, semantic_type))
            if not any(tracked is value for tracked, _ in getattr(self, "_expression_temporaries", ())):
                self._track_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]

    def _release_junction_call_temporaries(self, temporaries) -> None:
        for value, semantic_type in temporaries:
            if any(tracked_value is value for tracked_value, _ in getattr(self, "_expression_temporaries", ())):
                self._release_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]
            else:
                self._release_managed(value, semantic_type)

    def _junction_member_slot_type(self, semantic_type: SemanticType) -> ir.Type:
        """Return the type of the address of a member; ``None`` takes one byte."""
        return self._result_payload_llvm_type(semantic_type).as_pointer()  # type: ignore[attr-defined]

    def _enter_junction_parameter(self, builder, value, source_type: SemanticType, target_type: SemanticType, owned):
        """Convert a member to the type of its parameter, as an ordinary argument converts.

        A new value joins ``owned``, which `_leave_junction_parameters` releases after the call.
        """
        kinds = [kind.base if isinstance(kind, GenericType) else kind for kind in (source_type, target_type)]
        if (
            source_type == target_type
            or isinstance(source_type, JunctionType)
            or isinstance(target_type, PrimitiveType)
            or all(isinstance(kind, (ClassType, ProtocolType)) for kind in kinds)
        ):
            return self._coerce_junction_argument(builder, value, source_type, target_type)
        previous_builder = self._builder
        self._builder = builder
        try:
            value = self._prepare_destructuring_assignment_value(value, source_type, target_type)  # type: ignore[attr-defined]
        finally:
            self._builder = previous_builder
        if self._is_counted(target_type):  # type: ignore[attr-defined]
            owned.append((value, target_type))
        return value

    def _leave_junction_parameters(self, builder, owned) -> None:
        previous_builder = self._builder
        self._builder = builder
        try:
            for value, semantic_type in owned:
                self._release_expression_temporary(value, semantic_type)  # type: ignore[attr-defined]
        finally:
            self._builder = previous_builder

    def _emit_source_call_callback(
        self: Any,
        name: str,
        access: ASTNode,
        arguments: list[ASTNode],
        runtime_types: list[SemanticType],
        parameter_types: list[SemanticType],
        result_type: SemanticType,
        runtime_order: list[int],
        receiver: tuple[str, SemanticType] | None = None,
    ) -> ir.Function:
        """Emit the runtime callback for a call that the source could have, with one member for each argument.

        The receiver, if any, is the first value that the runtime gives.
        """
        call = access
        while call.type == ASTType.CLASS_MEMBER_ACCESS:
            call = call.children[0]
        pointer = ir.IntType(8).as_pointer()
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer.as_pointer(), pointer)),
            name=self._module_symbol_name(name),
        )
        previous_builder = self._builder
        previous_locals = self._locals
        previous_types = self._local_semantic_types
        previous_temporaries = getattr(self, "_expression_temporaries", [])
        previous_defaults = self._default_values
        self._default_values = {}  # One of them can have the name `self`.
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._expression_temporaries = []  # type: ignore[var-annotated]
            self._locals, self._local_semantic_types = {}, {}
            if receiver is not None:
                name, receiver_type = receiver
                address = self._builder.load(callback.args[0])
                self._locals[name] = self._builder.bitcast(address, self._llvm_type(receiver_type).as_pointer())
                self._local_semantic_types[name] = receiver_type
            self._analysis["node_types"][self._keep_synthetic_node(access)] = result_type
            self._analysis["node_types"][self._keep_synthetic_node(call)] = result_type
            for position, argument in enumerate(arguments):
                runtime_index = runtime_order.index(position + (receiver is not None))
                semantic_type = runtime_types[runtime_index]
                address = self._builder.load(
                    self._builder.gep(callback.args[0], [ir.Constant(ir.IntType(32), runtime_index)])
                )
                slot = self._builder.bitcast(address, self._junction_member_slot_type(semantic_type))
                if semantic_type != parameter_types[position]:
                    value = self._enter_junction_parameter(
                        self._builder,
                        self._builder.load(slot),
                        semantic_type,
                        parameter_types[position],
                        self._expression_temporaries,
                    )
                    semantic_type = parameter_types[position]
                    slot = self._builder.alloca(value.type, name="junction_method_argument_value")
                    self._builder.store(value, slot)
                self._locals[str(argument.value)] = slot
                self._local_semantic_types[str(argument.value)] = semantic_type
                self._analysis["node_types"][self._keep_synthetic_node(argument)] = semantic_type
            value = self._emit_member_access(access)
            output_type = ir.IntType(8) if result_type == NONE else self._llvm_type(result_type)
            if result_type == NONE:
                value = ir.Constant(output_type, 0)
            self._builder.store(value, self._builder.bitcast(callback.args[1], output_type.as_pointer()))
            self._forget_expression_temporary(value)
            self._drain_expression_temporaries()
            self._builder.ret_void()
        finally:
            for argument in arguments:
                self._analysis["node_types"].pop(id(argument), None)
            self._analysis["node_types"].pop(id(call), None)
            self._analysis["node_types"].pop(id(access), None)
            self._builder = previous_builder
            self._locals = previous_locals
            self._local_semantic_types = previous_types
            self._expression_temporaries = previous_temporaries
            self._default_values = previous_defaults
        return callback

    def _coerce_junction_argument(self, builder, value, source_type: SemanticType, target_type: SemanticType):
        if source_type == target_type:
            return value
        if (
            target_type == BOOL
            and isinstance(source_type, JunctionType)
            and self._junction_contains_only_bools(source_type)
        ):
            if value.type == ir.IntType(1):
                return value
            pointer = ir.IntType(8).as_pointer()
            runtime = self.module.globals.get("sigil_junction_collapse_bool") or ir.Function(  # type: ignore[attr-defined]
                self.module,  # type: ignore[attr-defined]
                ir.FunctionType(ir.IntType(8), (pointer,)),
                name="sigil_junction_collapse_bool",
            )
            return builder.trunc(builder.call(runtime, (value,)), ir.IntType(1), name="junction_condition")
        target_llvm_type = self._llvm_type(target_type)
        if self._protocol_value_type(target_type) and (  # type: ignore[attr-defined]
            isinstance(source_type, ClassType)
            or isinstance(source_type, GenericType)
            and isinstance(source_type.base, ClassType)
        ):
            if value.type == target_llvm_type:
                return value
            protocol = ir.Constant(target_llvm_type, None)
            protocol = builder.insert_value(protocol, builder.bitcast(value, ir.IntType(8).as_pointer()), 0)
            return builder.insert_value(protocol, self._junction_protocol_witness(source_type, target_type), 1)
        if self._protocol_value_type(target_type) and self._protocol_value_type(source_type):  # type: ignore[attr-defined]
            if value.type == target_llvm_type:
                return value
            return self._emit_parent_protocol_value(value, source_type, target_type, builder)  # type: ignore[attr-defined]
        if isinstance(source_type, ResultType) and isinstance(target_type, ResultType):
            previous_builder = self._builder
            self._builder = builder
            try:
                return self._coerce_result_value(value, source_type, target_type)
            finally:
                self._builder = previous_builder
        if isinstance(source_type, TupleType) and isinstance(target_type, TupleType):
            previous_builder = self._builder
            self._builder = builder
            try:
                return self._coerce_option_payload(value, target_type, source_type=source_type)
            finally:
                self._builder = previous_builder
        if isinstance(target_type, OptionType):
            if source_type == NONE:
                return ir.Constant(target_llvm_type, None)
            previous_builder = self._builder
            self._builder = builder
            try:
                return self._coerce_option_payload(value, target_type, source_type=source_type)
            finally:
                self._builder = previous_builder
        if isinstance(value.type, ir.IntType) and isinstance(target_llvm_type, ir.IntType):
            if value.type.width >= target_llvm_type.width:
                return value
            extension = "zext" if source_type == BYTE else "sext"
            return getattr(builder, extension)(value, target_llvm_type, name="junction_argument_integer_cast")
        if isinstance(value.type, ir.IntType) and isinstance(target_llvm_type, (ir.FloatType, ir.DoubleType)):
            conversion = "uitofp" if source_type == BYTE else "sitofp"
            return getattr(builder, conversion)(value, target_llvm_type, name="junction_argument_float_cast")
        if isinstance(value.type, ir.FloatType) and isinstance(target_llvm_type, ir.DoubleType):
            return builder.fpext(value, target_llvm_type, name="junction_argument_float_cast")
        if target_type == COMPLEX and isinstance(value.type, (ir.IntType, ir.FloatType, ir.DoubleType)):
            component = value
            if isinstance(value.type, ir.IntType):
                conversion = "uitofp" if source_type == BYTE else "sitofp"
                component = getattr(builder, conversion)(value, ir.DoubleType(), name="junction_complex_real")
            elif isinstance(value.type, ir.FloatType):
                component = builder.fpext(value, ir.DoubleType(), name="junction_complex_real")
            complex_value = ir.Constant(self._complex_type, None)
            complex_value = builder.insert_value(complex_value, component, 0)
            complex_value = builder.insert_value(complex_value, ir.Constant(ir.DoubleType(), 0.0), 1)
            slot = builder.alloca(self._complex_type, name="junction_complex_argument")
            builder.store(complex_value, slot)
            return slot
        if isinstance(value.type, ir.PointerType) and isinstance(target_llvm_type, ir.PointerType):
            return builder.bitcast(value, target_llvm_type, name="junction_argument_pointer_cast")
        return value
