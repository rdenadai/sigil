"""Read the receiver or the callee of a call before its arguments suspend, as ordinary code does."""

from dataclasses import replace

from src.analyzer.symbols import VariableSymbol
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from .members import VALUE_INDEX

# Metadata of an access that tells where its receiver is. A receiver in a local of its own needs none.
_RECEIVER_KEYS = {
    "junction_receiver_expression",
    "junction_receiver_symbol",
    "module_value_access",
    "module_value_symbol",
    "receiver_symbol",
    "receiver_type",
    "resolved_local_receiver",
    "resolved_receiver_symbol",
    "scalar_temporary_receiver",
}
# The variable that holds the receiver, by what found it.
_RECEIVER_SYMBOLS = ("resolved_local_receiver", "resolved_receiver_symbol", "junction_receiver_symbol")


class CalleeCPSCodegenMixin:
    def _cps_stage_callee(self, statement, position):
        """Bind what the call in the value of a statement reads before its arguments, if one of these suspends.

        A handler can replace the variable or the field while the arguments run. The method of a field chain
        that has effects also needs its receiver in a local, which is where its lowering reads it.
        Returns None when there is nothing to bind.
        """
        index = VALUE_INDEX.get(statement.type)
        if index is not None and len(statement.children) <= index:
            return None
        value = statement if index is None else statement.children[index]
        name = f".sigil.effect.callee.{position}"
        if value.type == ASTType.CLASS_MEMBER_ACCESS:
            staged = self._cps_receiver_binding(value, name)
        elif value.type == ASTType.CALL_EXPRESSION:
            staged = self._cps_closure_binding(value, name)
        else:
            return None
        if staged is None:
            return None
        read, kind, call = staged
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [read], read.token)
        self._cps_surface_type(binding, kind)
        self._cps_surface_type(call, self._node_semantic_type(value))
        if index is not None:
            children = [*statement.children[:index], call, *statement.children[index + 1 :]]
            call = self._cps_rebuild(statement, children=children)
        stages = [*self._cps_stage_binding(binding, name), call]
        return [*stages[:-1], *(self._cps_normalize_rest(call, f"{position}.called") or [call])]

    def _cps_surface_callee(self, value, prefix):
        """Return the call `value` after `prefix` binds what it reads before its arguments, which `prefix` runs too."""
        name = f".sigil.effect.callee.{self._cps_surface_number()}"
        if value.type == ASTType.CLASS_MEMBER_ACCESS:
            staged = self._cps_receiver_binding(value, name)
        else:
            staged = self._cps_closure_binding(value, name) if value.type == ASTType.CALL_EXPRESSION else None
        if staged is None:
            return value
        read, kind, call = staged
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [read], read.token)
        self._cps_surface_type(binding, kind)
        self._cps_surface_type(call, self._node_semantic_type(value))
        prefix.append(binding)
        return call

    def _cps_suspends_in_arguments(self, call):
        metadata = call.metadata
        return any(not self._handle_computation_is_pure(argument) for argument in call.children) or any(
            omitted and not self._cps_cleanup_expression_is_synchronous(argument)
            for argument, omitted in zip(
                metadata.get("bound_arguments") or (), metadata.get("bound_argument_defaults") or (), strict=False
            )
        )

    def _cps_replaced_variable(self, symbol):
        return symbol.reassigned or symbol.codegen_name in self._analysis.get("replaced_names", ())

    def _cps_receiver_binding(self, access, name):
        """Return the receiver of a method call, its type, and the call on the local `name`."""
        chain, call = [], access
        while call.type == ASTType.CLASS_MEMBER_ACCESS and len(call.children) == 1:
            chain.append(call)
            call = call.children[0]
        metadata = access.metadata
        if call.type != ASTType.CALL_EXPRESSION:
            return None
        if "module_member_call" in metadata:
            return self._cps_closure_binding(call, name)
        receiver = metadata.get("junction_receiver_expression")
        if isinstance(receiver, ASTNode) and not self._handle_computation_is_pure(receiver):
            return None
        if not self._cps_suspends_in_arguments(call) and not (
            len(chain) > 1 and self._analyzed_member_effects(chain[-1])
        ):
            return None
        if len(chain) == 1:
            symbol = next((metadata[key] for key in _RECEIVER_SYMBOLS if key in metadata), None)
            if isinstance(receiver, ASTNode):
                kind = self._node_semantic_type(receiver)
            elif symbol is None or not self._cps_replaced_variable(symbol):
                return None
            else:
                kind = symbol.type
                receiver = self._cps_variable_read(symbol, access.value, access.token)
        else:
            kind = chain[-1].metadata.get("receiver_type")
            receiver = self._cps_field_chain(chain) if kind is not None else None
        if receiver is None or kind is None:
            return None
        if self._type_substitutions:
            kind = self._substitute_type(kind, self._type_substitutions)
        kept = {key: value for key, value in metadata.items() if key not in _RECEIVER_KEYS}
        return receiver, kind, ASTNode(access.type, name, [call], access.token, kept)

    def _cps_field_chain(self, chain):
        """Return the read of the fields of a chain, which ends before the call."""
        target = chain[0].metadata.get("module_value_access")
        if target is chain[-1]:
            return self._cps_variable_read(chain[0].metadata["module_value_symbol"], target.value, target.token)
        copies = {}
        read = None
        for access in reversed(chain):
            metadata = dict(access.metadata)
            if read is None:
                metadata = {
                    key: item for key, item in metadata.items() if key not in {"receiver_type", "receiver_symbol"}
                }
            # A chain of a module variable names the member that it reads, which must be the copy.
            target = metadata.get("module_value_access")
            if target is not None and id(target) in copies:
                metadata["module_value_access"] = copies[id(target)]
            read = ASTNode(access.type, access.value, [] if read is None else [read], access.token, metadata)
            self._cps_surface_type(read, chain[-1].metadata["receiver_type"])
            copies[id(access)] = read
        return read

    def _cps_variable_read(self, symbol, name, token):
        metadata = {"resolved_symbol": symbol}
        if symbol.codegen_name is not None:
            metadata["codegen_name"] = symbol.codegen_name
        read = ASTNode(ASTType.IDENTIFIER, name, [], token, metadata)
        self._cps_surface_type(read, symbol.type)
        return read

    def _cps_closure_binding(self, call, name):
        """Return the variable with the closure that a call runs, its type, and the call of the local `name`."""
        symbol = call.metadata.get("resolved_symbol")
        read = call.metadata.get("junction_receiver_expression")
        if not isinstance(symbol, VariableSymbol) or not (
            self._cps_suspends_in_arguments(call)
            and (read is not None or self._cps_replaced_variable(symbol))
            or read is not None
            and not self._handle_computation_is_pure(read)
        ):
            return None
        kind = symbol.type
        if read is None:
            read = self._cps_variable_read(symbol, call.value, call.token)
        metadata = {
            key: value
            for key, value in call.metadata.items()
            if key not in {"codegen_name", "junction_receiver_expression"}
        }
        metadata["resolved_symbol"] = replace(symbol, name=name, codegen_name=None, reassigned=False)
        return read, kind, ASTNode(call.type, name, call.children, call.token, metadata)
