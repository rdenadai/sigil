"""Linear continuation frames for pure work after a performed operation."""

from llvmlite import ir

from src.analyzer.types import INT32, NONE, ClassType, CollectionType, RangeType
from src.parser.schema import ASTType

from .sequences import SequenceCPSCodegenMixin
from .normalize import NormalizeCPSCodegenMixin


class LinearCPSCodegenMixin(SequenceCPSCodegenMixin, NormalizeCPSCodegenMixin):
    def _cps_enter_runtime_scope(self):
        names = ("_set_locals", "_map_locals", "_class_locals", "_closure_locals", "_loop_targets")
        saved = {name: getattr(self, name, None) for name in names}
        for name in names:
            setattr(self, name, {} if name == "_closure_locals" else [])
        return saved

    def _cps_leave_runtime_scope(self, saved):
        for name, value in saved.items():
            if value is None:
                delattr(self, name)
            else:
                setattr(self, name, value)

    def _emit_linear_cps_entry(self, node, function, signature, argument_offset=1):
        if self._emit_sequence_cps_entry(node, function, signature, argument_offset):
            return True
        if self._emit_normalized_cps_entry(node, function, signature, argument_offset):
            return True
        statements = node.children
        cleanup = ()
        if len(statements) == 1 and statements[0].type == ASTType.TRY_STATEMENT:
            protected = statements[0]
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
            len(statements) < 2
            or signature.returns != INT32
            and not self._supported_managed_effect_type(signature.returns)
            or statements[0].type not in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            or statements[-1].type not in {ASTType.RETURN_STATEMENT, ASTType.CONDITIONAL_STATEMENT}
            or statements[-1].type == ASTType.RETURN_STATEMENT
            and not statements[-1].children
            or any(
                parameter != INT32
                and not self._supported_managed_effect_type(parameter)
                and not (isinstance(parameter, ClassType) and self._managed_runtime(parameter, "retain") is not None)
                for parameter in signature.parameters
            )
        ):
            return False
        binding = statements[0]
        suffix = statements[1:-1]
        returned = statements[-1]
        perform = binding.children[0]
        result = (
            self._pure_conditional_return(returned, signature.returns)
            if returned.type == ASTType.CONDITIONAL_STATEMENT
            else returned.children[0]
        )
        if (
            perform.type != ASTType.PERFORM_EXPRESSION
            or perform.children
            or self._node_semantic_type(perform) != INT32
            or result is None
            or not self._handle_computation_is_pure(result)
            or self._node_semantic_type(result) != signature.returns
        ):
            return False
        parameter_types = dict(
            zip((parameter.name for parameter in node.value.params), signature.parameters, strict=True)
        )
        scalar_locals = {binding.value.name}
        for statement in suffix:
            if statement.type == ASTType.CALL_EXPRESSION:
                if not self._handle_computation_is_pure(statement) or self._node_semantic_type(statement) != NONE:
                    return False
            elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                if self._node_semantic_type(statement) != INT32 or not self._handle_computation_is_pure(
                    statement.children[0]
                ):
                    return False
                scalar_locals.add(statement.value.name)
            elif statement.type == ASTType.FOR_STATEMENT:
                if (
                    len(statement.children) != 3
                    or not isinstance(self._node_semantic_type(statement.children[1]), RangeType)
                    or statement.children[2].type != ASTType.ASSIGNMENT_EXPRESSION
                    or statement.children[2].children[0].type != ASTType.IDENTIFIER
                    or statement.children[2].children[0].value not in scalar_locals
                    or not self._handle_computation_is_pure(statement)
                ):
                    return False
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                target = statement.children[0]
                if (
                    target.type != ASTType.CLASS_MEMBER_ACCESS
                    or not isinstance(parameter_types.get(str(target.value)), ClassType)
                    or self._node_semantic_type(target) != INT32
                    or not self._handle_computation_is_pure(statement.children[1])
                ):
                    return False
            elif statement.type == ASTType.CLASS_MEMBER_ACCESS:
                collection = parameter_types.get(statement.value)
                if (
                    not isinstance(collection, CollectionType)
                    or not collection.name.startswith("list[")
                    or not statement.children
                    or statement.children[0].type != ASTType.CALL_EXPRESSION
                    or statement.children[0].value != "append"
                    or any(not self._handle_computation_is_pure(arg) for arg in statement.children[0].children)
                ):
                    return False
            else:
                return False
        pointer = ir.IntType(8).as_pointer()
        outcome_type = self._effect_outcome_type(signature.returns)
        callback = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, ir.IntType(32))),
            name=f"{function.name}.effect.resume",
        )
        callback.linkage = "private"
        saved_builder = getattr(self, "_builder", None)
        saved_locals = getattr(self, "_locals", None)
        saved_types = getattr(self, "_local_semantic_types", None)
        saved_constructor = getattr(self, "_is_constructor", None)
        tracking_names = (
            "_list_locals",
            "_set_locals",
            "_map_locals",
            "_class_locals",
            "_option_locals",
            "_closure_locals",
            "_loop_targets",
        )
        saved_tracking = {name: getattr(self, name, None) for name in tracking_names}
        for name in tracking_names:
            setattr(self, name, {} if name == "_closure_locals" else [])
        self._is_constructor = False
        self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            payload_type = ir.LiteralStructType(
                (pointer, pointer, *[self._llvm_type(param) for param in signature.parameters])
            )
            payload = self._builder.bitcast(callback.args[0], payload_type.as_pointer())
            for index, (parameter, parameter_type) in enumerate(
                zip(node.value.params, signature.parameters, strict=True)
            ):
                self._locals[parameter.name] = self._builder.gep(
                    payload, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2 + index))
                )
                self._local_semantic_types[parameter.name] = parameter_type
            resumed = self._entry_alloca(ir.IntType(32), binding.value.name)
            self._builder.store(callback.args[1], resumed)
            self._locals[binding.value.name] = resumed
            self._local_semantic_types[binding.value.name] = INT32
            for statement in suffix:
                if statement.type in {
                    ASTType.VARIABLE_DECLARATION,
                    ASTType.CONSTANT_DECLARATION,
                    ASTType.FOR_STATEMENT,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._emit_function_block((statement,), function.name)
                else:
                    self._emit_expression(statement)
            value = self._emit_expression(result)
            if self._effect_value_is_borrowed(result):
                self._retain_managed(value, signature.returns)
            self._builder.ret(self._builder.insert_value(ir.Constant(outcome_type, None), value, 1))

            self._builder = ir.IRBuilder(function.append_basic_block("entry"))
            request = self._effect_step_request(
                perform, callback, *function.args[argument_offset:], capture_types=signature.parameters, cleanup=cleanup
            )
            suspended = self._builder.insert_value(ir.Constant(outcome_type, None), ir.Constant(ir.IntType(8), 1), 0)
            self._builder.ret(self._builder.insert_value(suspended, request, 2))
        finally:
            self._builder = saved_builder
            self._locals = saved_locals
            self._local_semantic_types = saved_types
            if saved_constructor is None:
                del self._is_constructor
            else:
                self._is_constructor = saved_constructor
            for name, value in saved_tracking.items():
                if value is None:
                    delattr(self, name)
                else:
                    setattr(self, name, value)
        return True
