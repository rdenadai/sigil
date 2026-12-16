"""Typed operation bindings read from a suspended CPS request."""

from llvmlite import ir

from src.analyzer.symbols import EffectSymbol
from src.analyzer.types import INT32, NONE


class CPSArgumentBindingsMixin:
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
