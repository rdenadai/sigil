"""Managed outcomes for effectful Callable execution."""

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    ArrayType,
    INT32,
    INT64,
    NONE,
    STRING,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    HandleType,
    IteratorType,
    JunctionType,
    MapType,
    MatrixType,
    OptionType,
    ProtocolType,
    RangeType,
    RecordType,
    ResultType,
    TupleType,
    UnionType,
)
from src.codegen.union_typeops import union_member_inline
from src.parser.schema import ASTType


class ManagedCPSCodegenMixin:
    def _cps_union_supported(self, semantic_type):
        return all(
            member in {BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
            or self._union_member_managed_handle(member)
            # Records, tuples and options sit inline after the scalar payload; each needs its own clone-safe layout.
            or union_member_inline(member)
            and self._cps_complex_aggregate_member(member)
            for member in semantic_type.members
        )

    def _cps_scalar_type(self, semantic_type):
        if semantic_type is None:
            return False
        if self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        return semantic_type == NONE or isinstance(
            self._llvm_type(semantic_type), (ir.IntType, ir.FloatType, ir.DoubleType)
        )

    def _cps_complex_result_variant(self, semantic_type):
        return (
            semantic_type in {COMPLEX, STRING}
            or self._cps_scalar_type(semantic_type)
            or isinstance(semantic_type, OptionType)
            and self._cps_complex_aggregate_member(semantic_type)
            or isinstance(semantic_type, UnionType)
            and self._cps_union_supported(semantic_type)
            or isinstance(semantic_type, (TupleType, RecordType, CollectionType, EnumType, MapType, MatrixType))
            and self._cps_supported_operation_result(semantic_type)
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, RecordType)
            and self._cps_supported_operation_result(semantic_type)
        )

    def _cps_complex_aggregate_member(self, kind):
        if isinstance(kind, OptionType):
            kind = kind.inner
            return (
                kind in {COMPLEX, STRING}
                or self._cps_scalar_type(kind)
                or isinstance(kind, OptionType)
                and self._cps_complex_aggregate_member(kind)
                or isinstance(kind, (TupleType, RecordType, ResultType))
                and self._cps_supported_operation_result(kind)
                or isinstance(kind, GenericType)
                and isinstance(kind.base, RecordType)
                and self._cps_supported_operation_result(kind)
                or isinstance(kind, CollectionType)
                and kind.name.startswith(("list[", "set["))
                or isinstance(kind, (EnumType, MapType, MatrixType))
                or isinstance(kind, UnionType)
                and self._cps_union_supported(kind)
            )
        return (
            kind in {COMPLEX, STRING}
            or self._cps_scalar_type(kind)
            or isinstance(kind, TupleType)
            and self._cps_supported_operation_result(kind)
            or isinstance(kind, RecordType)
            and self._cps_supported_operation_result(kind)
            or isinstance(kind, GenericType)
            and isinstance(kind.base, RecordType)
            and self._cps_supported_operation_result(kind)
            or isinstance(kind, ResultType)
            and all(self._cps_complex_result_variant(variant) for variant in (kind.success, kind.error))
            or isinstance(kind, CollectionType)
            and kind.name.startswith(("list[", "set["))
            or isinstance(kind, (EnumType, MapType, MatrixType))
            or isinstance(kind, UnionType)
            and self._cps_union_supported(kind)
        )

    def _cps_runtime_result_type(self, semantic_type):
        return (
            self._cps_scalar_type(semantic_type)
            or semantic_type == COMPLEX
            or isinstance(semantic_type, OptionType)
            and semantic_type.inner == COMPLEX
            or isinstance(semantic_type, OptionType)
            and (
                isinstance(semantic_type.inner, (OptionType, TupleType, RecordType, ResultType))
                or isinstance(semantic_type.inner, GenericType)
                and isinstance(semantic_type.inner.base, RecordType)
            )
            and self._type_ops_contains_complex(semantic_type.inner)
            and self._cps_supported_operation_result(semantic_type.inner)
            or isinstance(semantic_type, TupleType)
            and self._type_ops_contains_complex(semantic_type)
            and all(self._cps_complex_aggregate_member(kind) for kind in semantic_type.elements)
            or (
                isinstance(semantic_type, RecordType)
                or isinstance(semantic_type, GenericType)
                and isinstance(semantic_type.base, RecordType)
            )
            and self._type_ops_contains_complex(semantic_type)
            and all(
                self._cps_complex_aggregate_member(kind)
                for kind in self._record_field_types.get(self._record_layout_name(semantic_type), {}).values()
            )
            or isinstance(semantic_type, UnionType)
            and self._cps_union_supported(semantic_type)
            or isinstance(semantic_type, ResultType)
            and all(self._cps_complex_result_variant(kind) for kind in (semantic_type.success, semantic_type.error))
            or isinstance(semantic_type, (OptionType, ResultType))
            and not self._cps_contains_unsupported_value(semantic_type)
        )

    def _cps_contains_unsupported_value(self, semantic_type):
        if semantic_type == COMPLEX:
            return True
        if isinstance(semantic_type, UnionType):
            return not self._cps_union_supported(semantic_type)
        if isinstance(semantic_type, OptionType):
            return self._cps_contains_unsupported_value(semantic_type.inner)
        if isinstance(semantic_type, ResultType):
            return any(
                self._cps_contains_unsupported_value(variant)
                for variant in (semantic_type.success, semantic_type.error)
            )
        if isinstance(semantic_type, TupleType):
            return any(self._cps_contains_unsupported_value(element) for element in semantic_type.elements)
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            fields = self._record_field_types.get(self._record_layout_name(semantic_type), {})
            return any(self._cps_contains_unsupported_value(field) for field in fields.values())
        return False

    def _cps_supported_operation_result(self, semantic_type):
        if semantic_type is not None and self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        if isinstance(semantic_type, ResultType) and all(
            self._cps_complex_result_variant(kind) for kind in (semantic_type.success, semantic_type.error)
        ):
            return True
        if (
            isinstance(semantic_type, OptionType)
            and (
                isinstance(semantic_type.inner, (OptionType, TupleType, RecordType, ResultType))
                or isinstance(semantic_type.inner, GenericType)
                and isinstance(semantic_type.inner.base, RecordType)
            )
            and self._type_ops_contains_complex(semantic_type.inner)
        ):
            return self._cps_supported_operation_result(semantic_type.inner)
        if isinstance(semantic_type, TupleType) and all(
            self._cps_complex_aggregate_member(kind) for kind in semantic_type.elements
        ):
            return True
        if isinstance(semantic_type, RecordType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType)
        ):
            fields = self._record_field_types.get(self._record_layout_name(semantic_type), {})
            if fields and all(self._cps_complex_aggregate_member(kind) for kind in fields.values()):
                return True
        if (
            self._cps_contains_unsupported_value(semantic_type)
            and semantic_type != COMPLEX
            and not (isinstance(semantic_type, OptionType) and semantic_type.inner == COMPLEX)
            and not (isinstance(semantic_type, UnionType) and self._cps_union_supported(semantic_type))
        ):
            return False
        return (
            semantic_type == COMPLEX
            or isinstance(semantic_type, OptionType)
            and semantic_type.inner == COMPLEX
            or self._cps_runtime_result_type(semantic_type)
            or self._cps_managed_result_type(semantic_type)
        )

    def _cps_owned_value_type(self, semantic_type):
        if semantic_type is not None and self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        return self._cps_managed_result_type(semantic_type) or self._managed_value_needs_traversal(semantic_type)

    def _cps_clause_owns(self, kind):
        """Report whether a clause local of this type must release its value.

        A complex number lives in its own allocation without a reference count,
        so it is copied where other values are retained.
        """
        return self._cps_owned_value_type(kind) or self._type_ops_contains_complex(kind)

    def _cps_clause_acquire(self, value, kind):
        """Return a value the caller can own next to the original one."""
        if self._type_ops_contains_complex(kind):
            return self._acquire_value(value, kind)
        self._retain_managed(value, kind)
        return value

    def _cps_clause_release(self, value, kind):
        if self._type_ops_contains_complex(kind):
            self._release_typeops_value(value, kind)
        else:
            self._release_managed(value, kind)

    def _cps_clause_frame_captures(self, captures, managed_names, owned_names, first):
        """Give a frame its own captures and return their values and managed fields.

        ``owned_names`` move into the frame; ``managed_names`` stay with the caller.
        """
        values, managed = [], {}
        for index, (name, value, kind) in enumerate(captures, start=first):
            if name in managed_names | owned_names and self._cps_clause_owns(kind):
                managed[index] = kind
                if name in managed_names:
                    value = self._cps_clause_acquire(value, kind)
            values.append(value)
        return values, managed

    def _cps_frame_has_managed_values(self, kinds):
        return any(
            self._managed_runtime(kind, "retain") is not None
            or self._managed_value_needs_traversal(kind)
            or self._type_ops_contains_complex(kind)
            for kind in kinds
        )

    def _cps_managed_result_type(self, semantic_type):
        if self._cps_contains_unsupported_value(semantic_type):
            return False
        return (
            isinstance(semantic_type, (RecordType, TupleType))
            or isinstance(semantic_type, GenericType)
            and isinstance(semantic_type.base, (ClassType, RecordType, ProtocolType))
            or self._supported_managed_effect_type(semantic_type)
            or isinstance(
                semantic_type,
                (
                    ArrayType,
                    ClassType,
                    CollectionType,
                    FunctionType,
                    IteratorType,
                    JunctionType,
                    MapType,
                    ProtocolType,
                    RangeType,
                    HandleType,
                ),
            )
            and self._managed_runtime(semantic_type, "retain") is not None
        )

    def _cps_retain_resumed_argument(self, value, semantic_type, argument):
        if self._type_ops_contains_complex(semantic_type):
            return
        if argument.metadata.get("owned_typeops_result"):
            self._forget_expression_temporary(value)
        elif self._cps_owned_value_type(semantic_type) and self._effect_value_is_borrowed_as(argument, semantic_type):
            self._retain_managed(value, semantic_type)

    def _emit_managed_template_entry(self, node, function, signature):
        if (
            signature.returns != STRING
            or signature.parameters != (STRING,)
            or len(node.value.params) != 1
            or len(node.children) != 1
        ):
            return False
        statements = node.children
        cleanup = ()
        if node.children[0].type == ASTType.TRY_STATEMENT:
            protected = node.children[0]
            if len(protected.children) != 1 or protected.children[0].type != ASTType.FINALLY_CLAUSE:
                return False
            statements = protected.value
            cleanup = protected.children[0].children
            if any(
                statement.type != ASTType.CALL_EXPRESSION
                or not self._handle_computation_is_pure(statement)
                or self._node_semantic_type(statement) != NONE
                or any(child.type == ASTType.IDENTIFIER for child in self._nodes(statement))
                for statement in cleanup
            ):
                return False
        if (
            len(statements) != 2
            or statements[0].type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            or statements[1].type != ASTType.RETURN_STATEMENT
            or not statements[1].children
        ):
            return False
        binding, returned = statements
        perform = binding.children[0]
        template = returned.children[0]
        label = node.value.params[0].name
        if (
            perform.type != ASTType.PERFORM_EXPRESSION
            or perform.children
            or self._node_semantic_type(perform) != INT32
            or template.type != ASTType.STRING_TEMPLATE
            or self._node_semantic_type(template) != STRING
            or any(
                child.type not in {ASTType.IDENTIFIER, ASTType.STRING_LITERAL}
                or child.type == ASTType.IDENTIFIER
                and child.value not in {label, binding.value.name}
                for child in template.children
            )
        ):
            return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(STRING)
        callback = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, ir.IntType(32))),
            name=f"{function.name}.effect.resume",
        )
        callback.linkage = "private"
        saved_builder = getattr(self, "_builder", None)
        saved_locals = getattr(self, "_locals", None)
        saved_types = getattr(self, "_local_semantic_types", None)
        self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            frame_type = ir.LiteralStructType((pointer, pointer, pointer))
            frame = self._builder.bitcast(callback.args[0], frame_type.as_pointer())
            captured = self._builder.gep(frame, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)))
            picked = self._entry_alloca(ir.IntType(32), binding.value.name)
            self._builder.store(callback.args[1], picked)
            self._locals[label] = captured
            self._local_semantic_types[label] = STRING
            self._locals[binding.value.name] = picked
            self._local_semantic_types[binding.value.name] = INT32
            value = self._emit_expression(template)
            self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), value, 1))
            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            frame = self._effect_step_request(
                perform, callback, function.args[1], capture_types=(STRING,), cleanup=cleanup
            )
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, frame, 2))
        finally:
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
        return True

    def _emit_managed_frame_cleanup(self, release, statements, name):
        cleanup = self._emit_runtime_cleanup_callback(statements)
        combined = ir.Function(self.module, release.function_type, name=f"{name}.cleanup")
        combined.linkage = "private"
        saved_builder = self._builder
        self._builder = ir.IRBuilder(combined.append_basic_block("entry"))
        try:
            self._builder.call(cleanup, (combined.args[0],))
            self._builder.call(release, (combined.args[0],))
            self._builder.ret_void()
        finally:
            self._builder = saved_builder
        return combined

    def _emit_recursive_managed_handle(
        self, node, *, propagate_unmatched=False, propagate_clause=False, shared_environment=None
    ):
        result_type = self._node_semantic_type(node)
        if self._type_substitutions:
            result_type = self._substitute_type(result_type, self._type_substitutions)
        if not self._cps_managed_result_type(result_type):
            return None
        signature = self._runtime_cps_signature(node.children[0])
        if signature is None:
            return None
        captures = self._cps_outer_handler_captures(node) if shared_environment is None else shared_environment[2]
        if propagate_unmatched and not self._cps_unmatched_operations_supported(signature):
            return None
        for clause in node.children[1:]:
            if not clause.children:
                return None
            effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
            operation_signature = effect.operations.get(clause.value[1]) if isinstance(effect, EffectSymbol) else None
            if operation_signature is None or not self._cps_supported_operation_result(operation_signature[1]):
                return None
            if clause.value[2]:
                if any(
                    parameter == NONE or not self._cps_supported_operation_result(parameter)
                    for parameter in operation_signature[0]
                ):
                    return None
        clauses = self._cps_dispatch_clauses(node, signature, forwards=False)
        if clauses is None:
            return None
        step = self._emit_expression(node.children[0])
        outcome_type = self._effect_outcome_type(result_type)
        if step.type != outcome_type:
            return None
        if shared_environment is None:
            environment, layout = self._cps_handler_environment(captures)
        else:
            environment, layout, _ = shared_environment
        return self._emit_dispatched_handle(
            node,
            clauses,
            step,
            signature,
            (environment, layout, captures),
            forwards=False,
            propagates=propagate_unmatched or propagate_clause,
            shared=shared_environment is not None,
        )

    def _emit_managed_effect_entry(self, node, function, signature):
        result_type = signature.returns
        if (
            not self._supported_managed_effect_type(result_type)
            or len(node.children) != 1
            or node.children[0].type != ASTType.RETURN_STATEMENT
            or not node.children[0].children
        ):
            return False
        perform = node.children[0].children[0]
        if perform.type != ASTType.PERFORM_EXPRESSION or self._node_semantic_type(perform) != result_type:
            return False
        if node.value.params:
            if (
                len(node.value.params) != 1
                or signature.parameters != (result_type,)
                or len(perform.children) != 1
                or perform.children[0].type != ASTType.IDENTIFIER
                or perform.children[0].value != node.value.params[0].name
            ):
                return False
        elif perform.children:
            return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(result_type)
        callback = ir.Function(
            self.module, ir.FunctionType(outcome_type, (pointer, pointer)), name=f"{function.name}.effect.resume"
        )
        callback.linkage = "private"
        saved_builder = getattr(self, "_builder", None)
        try:
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), callback.args[1], 1))
            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            arguments = (function.args[1],) if perform.children else ()
            frame = self._effect_step_request(
                perform, callback, arguments=arguments, argument_types=(result_type,) if arguments else ()
            )
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, frame, 2))
        finally:
            self._builder = saved_builder
        return True
