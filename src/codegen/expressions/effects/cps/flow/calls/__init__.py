"""Compose effectful call outcomes with the caller's continuation."""

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, EffectSymbol
from src.analyzer.types import NONE, FunctionType
from src.parser.schema import ASTType


class CallCPSCodegenMixin:
    def _emit_cps_call_cleanup(self, statements, frame_type, captures):
        pointer = ir.IntType(8).as_pointer()
        callback = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (pointer,)),
            name=f".sigil.effect.call.finally.{len(self.module.globals)}",
        )
        callback.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        try:
            frame = self._builder.bitcast(callback.args[0], frame_type.as_pointer())
            zero = ir.Constant(ir.IntType(32), 0)
            for index, (name, (_, semantic_type)) in enumerate(captures.items()):
                self._locals[name] = self._builder.gep(frame, (zero, ir.Constant(ir.IntType(32), index)))
                self._local_semantic_types[name] = semantic_type
            self._emit_effect_cleanup(statements)
            self._builder.ret_void()
        finally:
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
        return callback

    def _cps_effectful_call(self, node):
        result_type = self._node_semantic_type(node)
        if result_type is not None and self._type_substitutions:
            result_type = self._substitute_type(result_type, self._type_substitutions)
        if node.type == ASTType.HANDLE_EXPRESSION:
            if not self._cps_supported_operation_result(result_type) or not node.children:
                return None
            return self._runtime_cps_signature(node.children[0])
        if node.type not in {
            ASTType.CALL_EXPRESSION,
            ASTType.CLASS_MEMBER_ACCESS,
        } or not self._cps_supported_operation_result(result_type):
            return None
        static_call = self._cps_module_static_call(node)
        if (
            node.type == ASTType.CLASS_MEMBER_ACCESS
            and static_call is None
            and (not node.children or node.children[0].type != ASTType.CALL_EXPRESSION)
        ):
            return None
        symbol = node.metadata.get("resolved_symbol")
        signature = (
            self._runtime_cps_method_signature(node)
            if node.type == ASTType.CLASS_MEMBER_ACCESS
            else self._runtime_cps_constructor_signature(node)
            if isinstance(symbol, ClassSymbol)
            else node.metadata.get("specialized_signature") or getattr(symbol, "type", None)
        )
        if isinstance(signature, FunctionType) and self._type_substitutions:
            signature = self._substitute_type(signature, self._type_substitutions)
        if not isinstance(signature, FunctionType) or not signature.effects - {"Blocking"}:
            return None
        call = static_call or (node.children[0] if node.type == ASTType.CLASS_MEMBER_ACCESS else node)
        omitted = call.metadata.get("bound_argument_defaults")
        if any(not self._handle_computation_is_pure(argument) for argument in call.children) or (
            omitted is None
            and any(signature.default_effects)
            or omitted is not None
            and any(used and effects for used, effects in zip(omitted, signature.default_effects, strict=False))
        ):
            return None
        for name in signature.effects - {"Blocking"}:
            effect = self._effect_symbol(name)
            if not isinstance(effect, EffectSymbol) or any(
                not self._cps_supported_operation_result(returned)
                or any(
                    parameter == NONE or not self._cps_supported_operation_result(parameter) for parameter in parameters
                )
                for parameters, returned in effect.operations.values()
            ):
                return None
        return signature

    def _emit_cps_call_stage(
        self, statement, statements, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue=None
    ):
        standalone = statement.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}
        call = statement if standalone else statement.children[0]
        signature = self._cps_effectful_call(call)
        result_type = self._node_semantic_type(statement)
        if self._type_substitutions:
            result_type = self._substitute_type(result_type, self._type_substitutions)
        if call.type == ASTType.HANDLE_EXPRESSION:
            captures = {
                name: (self._builder.load(slot), self._local_semantic_types[name])
                for name, slot in self._locals.items()
            }
            frame = captures or {".effect.empty": (ir.Constant(ir.IntType(8), 0), NONE)}
            environment, frame_type = self._emit_effect_heap_frame(frame)
            shared = (
                environment,
                frame_type,
                [(name, self._locals[name], kind) for name, (_, kind) in captures.items()],
            )
            previous_locals = self._locals
            self._locals = dict(previous_locals)
            parent = self._builder.bitcast(environment, frame_type.as_pointer())
            zero = ir.Constant(ir.IntType(32), 0)
            for index, name in enumerate(captures):
                self._locals[name] = self._builder.gep(parent, (zero, ir.Constant(ir.IntType(32), index)))
            try:
                call_type = self._node_semantic_type(call)
                if self._type_substitutions:
                    call_type = self._substitute_type(call_type, self._type_substitutions)
                emitter = (
                    self._emit_recursive_managed_handle
                    if self._cps_managed_result_type(call_type)
                    else self._emit_recursive_runtime_handle
                )
                step = emitter(call, propagate_unmatched=True, shared_environment=shared)
            finally:
                self._locals = previous_locals
            if step is None:
                raise self._unsupported_effect_code("Continuation lowering does not support this nested handle", call)
        else:
            step = self._emit_expression(call)
            captures = {
                name: (self._builder.load(slot), self._local_semantic_types[name])
                for name, slot in self._locals.items()
            }
            frame = captures or {".effect.empty": (ir.Constant(ir.IntType(8), 0), NONE)}
            environment, frame_type = self._emit_effect_heap_frame(frame)
        outcome_type = function.function_type.return_type
        pointer = ir.IntType(8).as_pointer()
        if cleanup is not None:
            action = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
            setter = self.module.globals.get("sigil_effect_frame_set_cleanup") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (pointer, action)), name="sigil_effect_frame_set_cleanup"
            )
            callback = self._emit_cps_call_cleanup(cleanup, frame_type, captures)
            self._builder.call(setter, (environment, callback))
            if parent_frame is not None:
                clearer = self.module.globals.get("sigil_effect_frame_clear_cleanup") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_clear_cleanup"
                )
                self._builder.call(clearer, (parent_frame,))
        continuation = ir.Function(
            self.module,
            ir.FunctionType(outcome_type, (pointer, self._result_payload_llvm_type(signature.returns))),
            name=f"{function.name}.effect.call.{len(self.module.globals)}",
        )
        continuation.linkage = "private"
        saved_builder, saved_locals, saved_types = self._builder, self._locals, self._local_semantic_types
        saved_options, saved_lists = self._option_locals, self._list_locals
        saved_scope = self._cps_enter_runtime_scope()
        self._builder = ir.IRBuilder(continuation.append_basic_block("entry"))
        self._locals, self._local_semantic_types = {}, {}
        self._option_locals, self._list_locals = [], []
        try:
            payload = self._builder.bitcast(continuation.args[0], frame_type.as_pointer())
            zero = ir.Constant(ir.IntType(32), 0)
            for index, (name, (_, semantic_type)) in enumerate(captures.items()):
                self._locals[name] = self._builder.gep(payload, (zero, ir.Constant(ir.IntType(32), index)))
                self._local_semantic_types[name] = semantic_type
            if standalone and self._cps_owned_value_type(result_type):
                self._release_managed(continuation.args[1], result_type)
            if not standalone:
                value = continuation.args[1]
                if value.type != self._llvm_type(result_type):
                    value = self._coerce_option_payload(value, result_type, source_type=signature.returns)
                slot = self._entry_alloca(value.type, statement.value.name)
                self._builder.store(value, slot)
                self._locals[statement.value.name] = slot
                semantic_type = result_type
                self._local_semantic_types[statement.value.name] = semantic_type
                self._track_managed_local(slot, semantic_type)
            self._emit_cps_sequence(
                statements,
                function,
                on_fallthrough,
                cleanup=cleanup,
                parent_frame=continuation.args[0],
                on_break=on_break,
                on_continue=on_continue,
            )
        finally:
            self._cps_leave_runtime_scope(saved_scope)
            self._builder, self._locals, self._local_semantic_types = saved_builder, saved_locals, saved_types
            self._option_locals, self._list_locals = saved_options, saved_lists
        enclosing = getattr(self, "_current_effect_signature", None)
        effects = signature.effects | (
            enclosing.effects if call.type == ASTType.HANDLE_EXPRESSION and enclosing else set()
        )
        if call.type == ASTType.HANDLE_EXPRESSION:
            for node in self._nodes(call.children[1:]):
                if node.type == ASTType.PERFORM_EXPRESSION:
                    effects |= {str(node.metadata.get("resolved_effect", node.value[0]))}
                elif node.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
                    nested = self._cps_effectful_call(node)
                    if nested is not None:
                        effects |= nested.effects
        layouts = {
            (name, operation): (parameters, returned)
            for name in sorted(effects - {"Blocking"})
            for operation, (parameters, returned) in self._effect_symbol(name).operations.items()
        }
        if self._builder.function is getattr(self, "_cps_inline_loop", None):
            completed = self._builder.function.append_basic_block("effect_call_completed")
            pending = self._builder.function.append_basic_block("effect_call_pending")
            self._builder.cbranch(
                self._builder.icmp_unsigned("==", self._builder.extract_value(step, 0), ir.Constant(ir.IntType(8), 0)),
                completed,
                pending,
            )
            saved_locals, saved_types = self._locals.copy(), self._local_semantic_types.copy()
            saved_tracking = self._save_managed_tracking()
            self._builder.position_at_end(completed)
            value = self._builder.extract_value(step, 1)
            if value.type != self._llvm_type(result_type):
                value = self._coerce_option_payload(value, result_type, source_type=signature.returns)
            slot = self._entry_alloca(value.type, statement.value.name)
            self._builder.store(value, slot)
            self._locals[statement.value.name] = slot
            self._local_semantic_types[statement.value.name] = result_type
            self._release_effect_heap_frame((environment, frame_type))
            self._emit_cps_sequence(
                statements,
                function,
                on_fallthrough,
                cleanup=cleanup,
                parent_frame=parent_frame,
                on_break=on_break,
                on_continue=on_continue,
            )
            self._builder.position_at_end(pending)
            self._locals, self._local_semantic_types = saved_locals, saved_types
            self._restore_managed_tracking(saved_tracking)
        bound = self._emit_cps_clause_select(step, environment, continuation, layouts)
        self._release_cps_managed_locals()
        self._builder.ret(bound)
