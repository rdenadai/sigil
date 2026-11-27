"""Typed operation bindings read from a suspended CPS request."""

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol
from src.analyzer.types import INT32, NONE


class CPSArgumentBindingsMixin:
    def _emit_heterogeneous_handler_bind(self, runner, step, layouts, environment=None, *, share_environment=False):
        pointer = ir.IntType(8).as_pointer()
        integer = ir.IntType(32)
        zero = ir.Constant(integer, 0)
        request = self._builder.extract_value(step, 2)
        frame = self._builder.bitcast(request, ir.LiteralStructType((pointer, pointer)).as_pointer())
        operation = self._builder.load(self._builder.gep(frame, (zero, zero)))
        strcmp = self.module.globals.get("strcmp") or ir.Function(
            self.module, ir.FunctionType(integer, (pointer, pointer)), name="strcmp"
        )
        result_slot = self._entry_alloca(step.type, "effect.delegated.result")
        merge = self._builder.function.append_basic_block("effect_delegated_merge")
        for (effect, name), (return_type, argument_types) in layouts.items():
            expected = self._effect_operation_name(effect, name)
            matches = self._builder.icmp_signed("==", self._builder.call(strcmp, (operation, expected)), zero)
            selected = self._builder.function.append_basic_block("effect_delegated_selected")
            next_operation = self._builder.function.append_basic_block("effect_delegated_next")
            self._builder.cbranch(matches, selected, next_operation)
            self._builder.position_at_end(selected)
            wrapped = self._emit_cps_handler_bind(
                runner,
                step,
                operation_type=return_type,
                argument_types=argument_types,
                environment=environment,
                share_environment=share_environment,
            )
            self._builder.store(wrapped, result_slot)
            self._builder.branch(merge)
            self._builder.position_at_end(next_operation)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(merge)
        return self._builder.load(result_slot)

    def _cps_operation_bindings_match(self, clause, expected_type):
        if not clause.value[2]:
            return True
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        signature = effect.operations.get(clause.value[1]) if isinstance(effect, EffectSymbol) else None
        return (
            signature is not None
            and len(signature[0]) == len(clause.value[2])
            and (
                signature[0] == (expected_type,) * len(clause.value[2])
                or expected_type == INT32
                and all(
                    parameter != NONE and self._cps_supported_operation_result(parameter) for parameter in signature[0]
                )
            )
        )

    def _cps_bind_operation_arguments(self, request, clause, semantic_type):
        if not clause.value[2]:
            return
        pointer = ir.IntType(8).as_pointer()
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        parameter_types = effect.operations[clause.value[1]][0]
        payload_type = ir.LiteralStructType((pointer, pointer, *[self._llvm_type(kind) for kind in parameter_types]))
        payload = self._builder.bitcast(request, payload_type.as_pointer())
        zero = ir.Constant(ir.IntType(32), 0)
        for index, (name, parameter_type) in enumerate(zip(clause.value[2], parameter_types, strict=True)):
            argument = self._builder.load(self._builder.gep(payload, (zero, ir.Constant(ir.IntType(32), 2 + index))))
            local = self._entry_alloca(argument.type, name)
            self._builder.store(argument, local)
            self._locals[name] = local
            self._local_semantic_types[name] = parameter_type
