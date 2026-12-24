"""What each kind of call does with the variables that it gets."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from src.analyzer.core_methods import core_method_root, core_signature
from src.analyzer.ownership.facts import PART, STORE, USE, Position, Variable
from src.analyzer.ownership.marks import finished_parameter, finishes_object, type_symbol
from src.analyzer.ownership.paths import MISUSED, PathMixin
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol
from src.analyzer.types import ProtocolType, TaskType
from src.parser.schema import ASTNode, ASTType

# Builtins whose result is one of their arguments, and those that put the argument in a new value.
_SAME_VALUE = frozenset({"min", "max", "abs", "spawn"})
_WRAPPERS = frozenset({"Ok", "Err"})
_STORING_METHODS = frozenset({"list.append", "list.insert", "list.set", "set.add", "map.set", "array.set"})
_EXIT = "sigil_process_exit"
LITERALS = frozenset(
    {
        ASTType.ARRAY_LITERAL,
        ASTType.MATRIX_LITERAL,
        ASTType.LIST_LITERAL,
        ASTType.TUPLE_LITERAL,
        ASTType.SET_LITERAL,
        ASTType.MAP_LITERAL,
        ASTType.MAP_ENTRY,
        ASTType.RECORD_LITERAL,
    }
)
# Expressions that give on the value of each of their parts.
_SAME_PARTS = frozenset(
    {ASTType.COALESCE_EXPRESSION, ASTType.CAST_EXPRESSION, ASTType.TRY_EXPRESSION, ASTType.NAMED_ARGUMENT}
)


class _CalleeNames(dict[str, Variable | None]):
    """The names that a default reads: the parameters, and names of the module, which hide those of the caller."""

    def __contains__(self, name: object) -> bool:
        return True

    def __missing__(self, name: str) -> None:
        return None


class CallMixin(PathMixin):
    # The call under an `await` or `spawn`, whose Task runs.
    running: ASTNode | None = None

    def call(self: Any, node: ASTNode, position: Position, children: Sequence[ASTNode] | None = None) -> None:
        """A call by name. A stage of a pipe gives its arguments apart."""
        children = node.children if children is None else children
        data = node.metadata
        receiver = data.get("junction_callable_receiver_expression")
        if isinstance(receiver, ASTNode):
            self.expression(receiver)
        elif (called := self.lookup(str(node.value))) is not None:
            self.use(called, node)
        symbol = data.get("resolved_symbol") or self.home.current_scope.lookup(str(node.value))
        if isinstance(symbol, FunctionSymbol) and symbol.is_builtin:
            given = position if symbol.name in _SAME_VALUE else USE
            if symbol.name in _WRAPPERS:
                given = PART if position == PART else STORE
            if symbol.name == "spawn":
                self.running = children[0] if children else None
            self.together(children, given)
            return
        self.together(children, call=node)
        if isinstance(symbol, ClassSymbol):
            for variable in (variable for child in children for variable in self.passed(child)):
                variable.given_to = symbol.name
        if (parameter := finished_parameter(symbol)) is not None:
            for argument in self.arguments_of(node, children, symbol, parameter):
                self.end_value(argument, node, str(symbol.name))
        if isinstance(symbol, FunctionSymbol) and symbol.native_intrinsic == _EXIT:
            self.state = None  # The program stops here.

    def together(
        self: Any,
        values: Sequence[ASTNode],
        position: Position = USE,
        first: Variable | None = None,
        call: ASTNode | None = None,
    ) -> None:
        """Follow values that the code around them uses together, after the last one is ready.

        So a later value must not end one that comes before it, nor `first`, the object of a method. The defaults
        that a `call` uses come after the values that it gives.
        """
        ready: list[tuple[Variable, object, ASTNode | None]]
        ready = [] if first is None or self.state is None else [(first, self.state.get(first), None)]
        for value in values:
            self.expression(value, position)
            if self.state is not None:
                ready.extend((variable, self.state.get(variable), value) for variable in self.passed(value))
        if call is not None and any(call.metadata.get("bound_argument_defaults") or ()):
            ready.extend(self.defaults(call, first))
        for variable, mark, place in ready:
            if self.state is not None and self.state.get(variable) is not mark:
                self.use(variable, place or (values[-1] if values else call))

    def defaults(self: Any, call: ASTNode, receiver: Variable | None) -> list[tuple[Variable, object, ASTNode | None]]:
        """Follow the defaults that a call uses, as if they were written in it, and return what they give."""
        data = call.metadata
        arguments = list(
            zip(data["bound_argument_names"], data["bound_arguments"], data["bound_argument_defaults"], strict=False)
        )
        names = _CalleeNames(self=receiver)
        for name, value, omitted in arguments:
            if not omitted:
                names[name] = next(iter(self.passed(value)), None)
        if not any(names.values()):
            return []  # A default can then only perform effects, which the call reports.
        ready: list[tuple[Variable, object, ASTNode | None]] = []
        site, self.site = self.site, self.site or call
        self.scopes.append(names)
        for name, value, omitted in arguments:
            if omitted:
                self.expression(value)
                given = self.passed(value)
                names[name] = next(iter(given), None)
                if self.state is not None:
                    ready.extend((variable, self.state.get(variable), call) for variable in given)
        self.scopes.pop()
        self.site = site
        return ready

    def arguments_of(
        self: Any, node: ASTNode, children: Sequence[ASTNode], symbol: FunctionSymbol, parameter: str
    ) -> list[ASTNode]:
        names = node.metadata.get("bound_argument_names", ())
        bound = node.metadata.get("bound_arguments", ())
        found = [value for name, value in zip(names, bound, strict=False) if name == parameter]
        return [value for value in found if isinstance(value, ASTNode)]

    def end_value(self: Any, value: ASTNode, node: ASTNode, name: str) -> None:
        """A call to `name` ends a value, which is a variable or has to be another expression."""
        while value.type == ASTType.NAMED_ARGUMENT or value.metadata.get("implicit_conversion"):
            value = value.children[0]
        variable = self.lookup(str(value.value)) if value.type == ASTType.IDENTIFIER else None
        if variable is None:
            for candidate in self.passed(value):
                self.report(
                    candidate, value, MISUSED, f"may be finished by `{name}` here: call `{name}` on the variable itself"
                )
            return
        self.end_variable(variable, node, name)

    def end_variable(self: Any, variable: Variable, node: ASTNode, name: str) -> None:
        if node.metadata.get("junction_distributed_arguments"):
            if self.use(variable, node):
                problem = f"would be finished by `{name}` once for each member of the junction"
                help = f"Evaluate the junction first, or loop over its values, and then call `{name}` with one value"
                self.report(variable, node, MISUSED, problem, help=help)
            return
        if isinstance(self.home.node_types.get(id(node)), TaskType) and self.running is not node:
            if self.use(variable, node):
                problem = f"is finished by `{name}` only when the call runs: write `await` or `spawn` before the call"
                self.report(variable, node, MISUSED, problem)
            return
        self.finish(variable, node, f"finished by `{name}`")

    def passed(self: Any, node: ASTNode) -> list[Variable]:
        """The variables whose value an expression can give."""
        return [variable for variable, inside in self.contents(node) if not inside]

    def contents(self: Any, node: ASTNode) -> list[tuple[Variable, bool]]:
        """The variables that the value of an expression can be, or can have inside of it."""
        found: list[tuple[Variable, bool]] = []
        pending = [(node, False)]
        while pending:
            part, inside = pending.pop()
            parts: Sequence[ASTNode] = ()
            if part.type == ASTType.IDENTIFIER:
                if (variable := self.lookup(str(part.value))) is not None:
                    found.append((variable, inside))
            elif part.type == ASTType.TERNARY_EXPRESSION:
                parts = part.children[1:]
            elif part.type in {ASTType.MATCH_EXPRESSION, ASTType.MATCH_STATEMENT}:
                parts = [arm.children[-1] for arm in part.children]
            elif part.type == ASTType.HANDLE_EXPRESSION:
                parts = part.children[:1]
            elif part.type in _SAME_PARTS:
                parts = part.children
            elif part.type in LITERALS:
                parts, inside = part.children, True
            elif part.type in {ASTType.CALL_EXPRESSION, ASTType.PIPE_EXPRESSION}:
                call = part.children[-1] if part.type == ASTType.PIPE_EXPRESSION else part
                if call.value in _SAME_VALUE or call.value in _WRAPPERS:
                    parts = [*part.children[:-1], *call.children] if call is not part else part.children
                    inside = inside or call.value in _WRAPPERS
            pending.extend((item, inside) for item in parts)
        return found

    # Members.

    def _class_member_access(self: Any, node: ASTNode, position: Position = USE) -> None:
        data = node.metadata
        if not node.children:
            self.receiver(node)
            return
        member, running = node.children[0], self.running is node
        if "module_member_call" in data or "module_class_static_call" in data:
            while member.type != ASTType.CALL_EXPRESSION:
                member = member.children[0]
            if running:
                self.running = member
            if "module_member_call" in data:
                self.call(member, position)
            else:
                self.together(member.children, call=member)
            self.performed(member)
            return
        variable = self.receiver(node)
        direct = True
        if variable is not None and self.clones(member):
            self.report(variable, node, MISUSED, f"is {variable.word} and cannot have a copy")
        while member.type != ASTType.CALL_EXPRESSION:
            if not member.children:
                return
            member, direct = member.children[0], False
        storing = member.metadata.get("builtin_member") in _STORING_METHODS
        self.together(member.children, STORE if storing else USE, variable, member)
        if direct and "builtin_member" not in member.metadata and self.ends_object(member):
            if running:
                self.running = member
            expression = data.get("junction_receiver_expression")
            if variable is not None:
                self.end_variable(variable, member, str(member.value))
            elif isinstance(expression, ASTNode):
                self.end_value(expression, member, str(member.value))
        self.performed(member)

    def receiver(self: Any, node: ASTNode) -> Variable | None:
        """Use the value before the first dot, and return its variable."""
        expression = node.metadata.get("junction_receiver_expression")
        if isinstance(expression, ASTNode):
            self.expression(expression)
            return None
        if (variable := self.lookup(str(node.value))) is not None:
            self.use(variable, node)
        return variable

    def clones(self: Any, member: ASTNode) -> bool:
        """Whether a member is a call of the `clone` that copies its object."""
        if member.type != ASTType.CALL_EXPRESSION or member.value != "clone":
            return False
        if "provided_method" in member.metadata:
            return True
        kind = member.metadata.get("receiver_type")
        owner = type_symbol(self.home, kind or ProtocolType(str(member.metadata.get("resolved_method_owner"))))
        if isinstance(owner, ProtocolSymbol):
            return core_signature(owner.methods.get("clone"))
        return isinstance(owner, ClassSymbol) and core_method_root(owner, "clone") is not None

    def ends_object(self: Any, member: ASTNode) -> bool:
        name, data = str(member.value), member.metadata
        method = self.home._called_methods.get(id(member))
        if finished_parameter(method) is not None:
            return True
        owner = type_symbol(self.home, data.get("receiver_type"))
        if finishes_object(owner, name):
            return True
        required = data.get("resolved_method_owner")
        if method is not None or required is None:
            return False
        protocol = self.home.current_scope.lookup(str(required))
        if not isinstance(protocol, ProtocolSymbol):
            protocol = self.home._lookup_symbol_by_codegen_name(str(required))
        return finishes_object(protocol, name)

    def _safe_member_expression(self: Any, node: ASTNode, position: Position = USE) -> None:
        """`value?.member`: the arguments run only when there is a value, and without one there is nothing to end."""
        receiver = node.children[0]
        access = node.metadata.get("safe_member_access")
        if not isinstance(access, ASTNode):
            for child in node.children:
                self.expression(child)
            return
        variable = self.lookup(str(receiver.value)) if receiver.type == ASTType.IDENTIFIER else None
        self.expression(receiver)
        self.scopes.append({str(access.value): variable})
        before = self.snapshot()
        self.expression(access)
        self.scopes.pop()
        if self.state is not None and before is not None and variable is not None and variable in self.state:
            before[variable] = self.state[variable]
        self.meet((before, node, "when the value before `?.` is None"), (self.state, node, "when it is not None"))

    # Pipes.

    def _pipe_expression(self: Any, node: ASTNode, position: Position = USE) -> None:
        left, right = node.children
        if (lowered := node.metadata.get("pipe_member_call")) is not None:
            if self.running is node:
                self.running = lowered
            self.expression(lowered, position)
        elif "resolved_symbol" in node.metadata or "junction_callable_receiver_expression" in node.metadata:
            children = [left, *(right.children if right.type == ASTType.CALL_EXPRESSION else ())]
            stage = ASTNode(ASTType.CALL_EXPRESSION, right.value, children, node.token, node.metadata)
            if self.running is node:
                self.running = stage
            if (kind := self.home.node_types.get(id(node))) is not None:
                self.home._record_type(stage, kind)
            self.call(stage, position)
        else:
            self.expression(left)
            variable = self.lookup(str(left.value)) if left.type == ASTType.IDENTIFIER else None
            self.scopes.append({"_": variable})
            self.expression(right, position)
            self.scopes.pop()

    # Effects.

    def performed(self: Any, node: ASTNode) -> None:
        """A handler of an effect that this call performs can resume twice, and runs the code after the call again."""
        for effect in sorted(node.metadata.get("performed_effects", ())):
            operations = frozenset(self.home._effect_operations.get(effect, ()))
            self.hold_for(node, f"a call that performs `{effect}`", effect, operations)

    def hold_for(self: Any, node: ASTNode, text: str, effect: str, operations: frozenset[str]) -> None:
        for depth in reversed(range(len(self.handlers))):
            operations -= self.handlers[depth].get(effect, set())
            if not operations:
                self.hold(node, text, depth)
                return
        self.outward.setdefault((effect, operations), (node, text))
        self.hold(node, text)


__all__ = ["CallMixin"]
