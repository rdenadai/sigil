"""What members, methods, constructors and junctions add to the facts of a body."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from src.analyzer.expressions.builtin_members import MUTATING_METHODS, VALUE_METHODS
from src.analyzer.ownership.marks import finished_parameter
from src.analyzer.purity.calls import Arguments
from src.analyzer.purity.cells import ELEMENT, PARAMETER, Cell, join
from src.analyzer.purity.facts import (
    BLOCKING,
    BOUND_CALL,
    EXTERNAL,
    PROMISE,
    Facts,
    UNKNOWN,
    signature_of,
)
from src.analyzer.purity.texts import CLONE, COMPARE, EQUALS, HASH, OPERATIONS, TO_STRING
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.types import (
    ArrayType,
    ClassType,
    CollectionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    ProtocolType,
    SemanticType,
    TypeParameterType,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType

_READING_METHODS = VALUE_METHODS | {"contains", "len", "search"}


class MemberScannerMixin:
    program: Any
    home: Any
    frame: Any
    verb: str

    def _class_member_access(self: Any, node: ASTNode) -> Cell | None:
        data = node.metadata
        if "junction_member_plan" in data:
            return self.junction_member(node)
        if isinstance(access := data.get("module_value_access"), ASTNode):
            symbol = data["module_value_symbol"]
            return self.descend(self.module_variable(symbol, node), access.children[0], node)
        if "module_member" in data:
            return self.named(data.get("resolved_symbol"), node)
        if not node.children:
            return self.receiver(node)
        member = node.children[0]
        if (requirement := data.get("static_requirement")) is not None:
            return self.call_requirement(member, None, self.arguments(member, member.children), requirement)
        if "static_type" in data:
            return self.static_value(node)
        if "module_member_call" in data or "module_class_static_call" in data:
            while member.type != ASTType.CALL_EXPRESSION:
                member = member.children[0]
            if "module_member_call" in data:
                return self.call(member, str(member.value), member.children)
            return self.call_method(member, None, node)
        return self.descend(self.receiver(node), member, node)

    def receiver(self: Any, node: ASTNode) -> Cell | None:
        """The value before the first dot of a member access."""
        data = node.metadata
        if isinstance(expression := data.get("junction_receiver_expression"), ASTNode):
            return self.expression(expression)
        name = "self" if node.value == "super" else str(node.value)
        known, value = self.lookup(name)
        if known:
            return value
        symbol = data.get("resolved_receiver_symbol") or data.get("resolved_local_receiver")
        symbol = symbol or data.get("receiver_symbol") or self.home.current_scope.lookup(name)
        if name == "self" and not isinstance(symbol, VariableSymbol):
            return self.unknown()  # The method around the call in question.
        return self.named(symbol, node)

    def descend(self: Any, holder: Cell | None, member: ASTNode, node: ASTNode) -> Cell | None:
        while True:
            if member.type == ASTType.CALL_EXPRESSION:
                return self.call_method(member, holder, node)
            holder = holder.field(str(member.value)) if holder is not None else None
            if not member.children:
                return holder
            member = member.children[0]

    def member_holder(self: Any, target: ASTNode) -> tuple[Cell | None, str]:
        """The object whose field a member access names, and the name of the field."""
        if isinstance(access := target.metadata.get("module_value_access"), ASTNode):
            holder, member = self.module_variable(target.metadata["module_value_symbol"], target), access.children[0]
        else:
            holder, member = self.receiver(target), target.children[0]
        while member.children:
            holder = holder.field(str(member.value)) if holder is not None else None
            member = member.children[0]
        if "junction_member_plan" in target.metadata and holder is not None:
            holder = holder.field(ELEMENT)  # The write reaches every value of the junction.
        return holder, str(member.value)

    def _safe_member_expression(self: Any, node: ASTNode) -> Cell | None:
        value = self.expression(node.children[0])
        access = node.metadata.get("safe_member_access")
        if not isinstance(access, ASTNode):
            self.add((UNKNOWN,), node, "has a member access that cannot be checked")
            return self.unfollowed((value,), node, self.type_of(node))
        self.scopes.append((self.frame, {str(access.value): value}))
        result = self.expression(access)
        self.scopes.pop()
        return result

    def _string_template(self: Any, node: ASTNode) -> None:
        for child in node.children:
            self.text(self.expression(child), self.type_of(child), child)

    def call_method(self: Any, member: ASTNode, receiver: Cell | None, node: ASTNode) -> Cell | None:
        name = str(member.value)
        arguments = self.arguments(member, member.children)
        data = member.metadata
        if "builtin_member" in data:
            self.compare_elements(member, receiver, arguments)
            return self.call_builtin_method(name, data["builtin_member"], receiver, arguments, node)
        if "provided_method" in data:
            kind = data["provided_method"]
            if name in {"iter", "reversed"}:
                return self.iterator_of(receiver, member, kind)
            if name == EQUALS:
                self.compare(receiver, next(iter(arguments.values()), None), kind, member)
            elif name == COMPARE:
                self.order(receiver, next(iter(arguments.values()), None), kind, member)
            elif name == CLONE:
                self.copy_keys(receiver, kind, member)
                return self.operate(CLONE, (receiver,), kind, member)
            elif name in {HASH, TO_STRING}:
                self.operate(name, (receiver,), kind, member)
            return None
        if "json_receiver" in data and self.program.json_function(data["json_receiver"], name) is not None:
            return self.call_json(member, data["json_receiver"], {"value": receiver}, node)
        method = self.home._called_methods.get(id(member))
        if method is None:
            return self.call_requirement(member, receiver, arguments)
        arguments["self"] = receiver
        bindings = dict(zip(method.type_parameters, data.get("resolved_type_arguments", ()), strict=False))
        self.apply_defaults(method, member, arguments, bindings)
        if name == "new":
            owner = self.program.type_symbol(data.get("receiver_type"), self.home)
            return self.construct(owner, data.get("receiver_type"), arguments, member)
        kind = data.get("receiver_type")
        return self.call_class_method(method, kind, arguments, member, bindings, around=data.get("super_class"))

    def iterator_of(self: Any, source: Cell | None, node: ASTNode, kind: SemanticType) -> Cell | None:
        """The iterator that `x.iter()` or `x.reversed()` makes of a built-in type. That of an iterator is itself."""
        if isinstance(kind, IteratorType):
            return source
        result = Cell()
        if (element := self.element(source, kind)) is not None:
            join(result.field(ELEMENT), element)
        return result

    def call_class_method(
        self: Any,
        method: FunctionSymbol,
        kind: SemanticType | None,
        arguments: Arguments,
        node: ASTNode,
        bindings: dict[str, SemanticType] | None = None,
        *,
        around: str | None = None,
    ) -> Cell | None:
        """Call a method and, unless it is static or reached through `super`, every override that can run instead."""
        base = kind.base if isinstance(kind, GenericType) else kind
        owner = self.program.type_symbol(base, self.home) or self.program.owner_of(method)
        targets: Iterable[FunctionSymbol] = (method,)
        # An override of a pure method is pure, or the check of the class says that it is not.
        promised = signature_of(method).pure
        if around is not None:
            # `super` goes to the next class of the object, which a subclass of this one can change.
            here = self.program.type_symbol(ClassType(around), self.home)
            targets = self.program.next_methods(here, method.name) if here is not None else targets
        elif owner is not None and not method.is_static:
            targets = self.program.implementations(owner, method)
        result = None
        for target in targets:
            holder = self.program.owner_of(target)
            # An override can give its type parameters other names.
            given = zip(target.type_parameters, method.type_parameters, strict=False)
            types = {
                **self.unknown_types(owner, holder),
                **{own: bindings[name] for own, name in given if bindings and name in bindings},
                **self.class_bindings(owner, holder, kind),
            }
            self.verb = "calls" if target is method else "can call the override"
            name = holder.name if holder is not None else ""
            called = self.call_function(target, dict(arguments), node, types, name, promised=promised)
            self.verb = "calls"
            result = join(result, called)
        return result

    def class_bindings(self: Any, owner: Any, holder: Any, kind: Any) -> dict[str, SemanticType]:
        if owner is None or holder is None or not isinstance(kind, (ClassType, GenericType)):
            return {}
        name = owner.name_of_base(holder)
        return self.home._base_type_bindings(owner, name, kind) if name is not None else {}

    def call_requirement(
        self: Any, member: ASTNode, receiver: Cell | None, arguments: Arguments, method: FunctionSymbol | None = None
    ) -> Cell:
        """Call a method of a protocol, through a protocol value or a bounded type parameter."""
        data, name = member.metadata, str(member.value)
        kind = data.get("default_type_substitutions", {}).get("Self")
        text = self.calls(f"{kind}.{member.value}" if kind is not None else str(member.value))
        given = {**arguments, "self": receiver}
        protocol = self.home._type_named(str(data.get("resolved_method_owner")))
        if not isinstance(protocol, ProtocolSymbol) and kind is not None:
            bound = self.home._lookup_symbol_by_codegen_name(str(data.get("resolved_method_owner")))
            protocol = bound or self.program.type_symbol(kind, self.home)
        if method is None and isinstance(protocol, ProtocolSymbol):
            method = protocol.methods.get(name)
        if method is not None:
            self.apply_defaults(method, member, given, data.get("default_type_substitutions", {}))
        if (
            name in OPERATIONS
            and self.is_core_method(method, protocol)
            and isinstance(kind, (ProtocolType, GenericType))
        ):
            self.operate(name, (receiver, *arguments.values()), kind, member)
            return Cell()
        leak: tuple[str, ...] | None = ()
        if method is None or BLOCKING in signature_of(method).effects:
            self.add((UNKNOWN,) if method is None else (BLOCKING,), member, text)
        elif signature_of(method).pure:
            leak = None
        elif isinstance(kind, TypeParameterType):
            leak = (self.fact_name(kind), str(member.value))
            self.add((BOUND_CALL, *leak), member, text)
        else:
            help = f"Declare '{member.value}' with `pure fn` in the protocol '{kind}'"
            self.add((UNKNOWN,), member, f"{text}, which the protocol does not declare pure", help=help)
        if finished_parameter(method) is not None:
            self.write(receiver, member, f"{text}, which finishes it")
        if method is not None:
            self.performs(signature_of(method).effects, member, str(member.value))
        if leak is not None:
            self.leak(given.values(), member, f"{text}, which can change it", leak)
        returns = signature_of(method).returns if method is not None else None
        result = self.unfollowed(given.values(), member, returns, known=method is not None)
        if result is not None:
            # An object that a class of the program keeps can be the result, too.
            for target in self.program.methods_named(str(member.value)):
                facts = self.program.facts(self.program.unit(target))
                for _, root in facts.result:
                    if root.kind != PARAMETER:
                        join(result, self.outside(root))
        return result

    def call_builtin_method(
        self: Any, name: str, full_name: str, receiver: Cell | None, arguments: Arguments, node: ASTNode
    ) -> Cell | None:
        if full_name.startswith("pointer."):
            if name in {"read", "write"}:
                self.add((EXTERNAL,), node, "uses the memory behind a C pointer")
            return Cell(opaque=True)
        if receiver is None:
            # A string: what its methods return is new.
            return Cell()
        element = receiver.field(ELEMENT)
        if name in MUTATING_METHODS and full_name != "matrix.sort":  # That one returns a sorted copy.
            self.write(receiver, node, f"calls '{name}' on it")
            for cell in arguments.values() if name != "sort" else ():
                join(element, cell)
        elif name in {"keys", "values"}:
            result = Cell()
            join(result.field(ELEMENT), element)
            return result
        elif name == "get":
            join(element, arguments.get("fallback"))
        elif full_name.startswith("matrix."):
            return Cell()  # A copy, a new collection, or a number.
        elif name not in _READING_METHODS:
            self.add((UNKNOWN,), node, self.calls(name))
            return self.unfollowed((receiver, *arguments.values()), node, None, text=f"'{name}'")
        return element

    def compare_elements(self: Any, member: ASTNode, receiver: Cell | None, arguments: Arguments) -> None:
        """Add what a method of a collection does to find a value."""
        name, kind = str(member.value), member.metadata.get("builtin_receiver")
        value = next(iter(arguments.values()), None)
        element = receiver.field(ELEMENT) if receiver is not None else None
        if isinstance(kind, MapType) and name == "contains" and "value" in arguments:
            self.compare(element, value, kind.value, member)
        elif isinstance(kind, MapType) and name in {"contains", "get", "remove", "set"}:
            self.look_up(element, value, kind.key, member)
        elif isinstance(kind, CollectionType) and kind.name.startswith("set["):
            if name in {"add", "contains", "remove"}:
                self.look_up(element, value, kind.element, member)
        elif isinstance(kind, (ArrayType, CollectionType)) and name == "contains":
            self.compare(element, value, kind.element, member)
        elif isinstance(kind, CollectionType) and name == "search":
            self.order(element, value, kind.element, member)
        elif isinstance(kind, CollectionType) and name == "sort":
            order, found = kind.element, element
            if "by" in arguments:
                by = self.type_of(member.metadata["bound_arguments"][0])
                order, found = by.returns, self.call_value(arguments["by"], by, {"0": element}, member, "the callback")
            self.order(found, found, order, member)

    def construct(self: Any, symbol: Any, kind: Any, arguments: Arguments, node: ASTNode) -> Cell:
        """Create an object: the initializers of its fields and its constructor run."""
        created = self.new()
        if not isinstance(symbol, ClassSymbol):
            self.add((UNKNOWN,), node, "creates an object that cannot be checked")
            return created
        order = self.program.order(symbol)
        first = next((owner for owner in order if "new" in owner.methods), None)
        without_super = False
        for owner in order:
            types = self.class_bindings(symbol, owner, kind)
            if (fields := self.program.class_unit(owner)) is not None:
                self.apply_unit(fields, symbol.name, {"self": created}, node, types, created=True)
            if (constructor := owner.methods.get("new")) is not None:
                # The first one gets the arguments. `super` gives the others theirs, or they run without any. In a
                # class without a constructor, an argument is for the ones that have a parameter with its name.
                given = dict.fromkeys(constructor.type.parameter_names)
                if owner is first or first is not symbol:
                    given |= arguments
                omitted = self.omitted(node)
                if without_super:
                    # Nothing passes an argument to it, so it runs with its defaults. An argument of the class's own
                    # constructor can have the name of a parameter here, and is not for it.
                    omitted |= given.keys() - (arguments.keys() if first is not symbol else set())
                given["self"] = created
                self.apply_defaults(constructor, node, given, types, omitted)
                without_super = not self.program.calls_super(constructor)
                self.call_function(constructor, given, node, types, owner.name, created=True)
        self.keep_promises(symbol, kind, node)
        return created

    def fill_fields(self: Any, constructor: Any, created: Cell | None) -> None:
        """Give the object of a constructor the values that its fields have before the constructor runs."""
        owner = self.program.owner_of_function(constructor)
        for base in self.program.order(owner) if owner is not None else ():
            if (fields := self.program.class_unit(base)) is not None:
                self.apply_structure(self.program.facts(fields), {"self": created})

    def remove_constructor_promises(
        self: Any, facts: Facts, unit: Any, node: ASTNode, bindings: dict[str, SemanticType]
    ) -> None:
        """A call through a pure base sees an override after construction erased its class arguments."""
        base = self.home._called_methods.get(id(node))
        if base is None or not signature_of(base).pure or base.is_static or node.metadata.get("super_class"):
            return
        holder = self.program.owner_of_function(unit)
        if holder is None or base.name not in self.program.promised_methods(holder):
            return
        method = holder.methods.get(base.name)
        if method is None or method is base or self.program.unit(method) is not unit or not signature_of(method).pure:
            return
        # keep_promises checks exactly these obligations at each construction. Method arguments,
        # aliases and writes still belong to the call. Only edit the fresh copy from Facts.promised.
        for fact in list(facts.found):
            if fact[0] == PROMISE and fact[1] in holder.type_parameters and fact[1] not in method.type_parameters:
                if isinstance(bindings.get(fact[1]), UnknownType):
                    del facts.found[fact]

    def keep_promises(self: Any, symbol: ClassSymbol, kind: Any, node: ASTNode) -> None:
        """Check the type arguments of an object for the methods that are pure because a base class says so."""
        for name in self.program.promised_methods(symbol):
            method = self.home._find_method(symbol, name)
            unit = self.program.unit(method) if method is not None else None
            if unit is not None and signature_of(method).pure:
                types = self.class_bindings(symbol, self.program.owner_of(method), kind)
                for fact in self.program.facts(unit).promised(name).found:
                    # A call of the method gives its own type parameters.
                    if fact[0] == PROMISE and fact[1] not in method.type_parameters:
                        for argument in self.type_arguments(fact[1], types):
                            self.bound_call(fact, argument, node, self.calls(symbol.name), unit)

    def call_super(self: Any, node: ASTNode, children: Sequence[ASTNode]) -> None:
        """Call the constructors that can come next. A named argument can be for any of them."""
        arguments = self.arguments(node, children)
        arguments["self"] = self.lookup("self")[1] or self.unknown()
        owner = self.program.owner_of_function(self.frame.function)
        for constructor in self.program.next_constructors(owner) if owner is not None else ():
            base = self.program.owner_of(constructor)
            given = {**dict.fromkeys(constructor.type.parameter_names), **arguments}
            self.apply_defaults(constructor, node, given, {})
            self.call_function(constructor, given, node, self.class_bindings(owner, base, owner.type), base.name)

    def record_defaults(self: Any, node: ASTNode, record: Cell) -> None:
        symbol = self.home.current_scope.lookup(str(node.value))  # The record, or the variant of an enum.
        supplied = {str(child.value) for child in node.children}
        if any(child.type == ASTType.SPREAD_EXPRESSION for child in node.children):
            return
        for name, unit in self.program.record_units(symbol):
            if name not in supplied:
                value = self.apply_unit(unit, f"{symbol.name}' for the default of '{name}", {}, node, {})
                if value is not None:
                    join(record.field(name), value)

    # Junctions.

    def junction_member(self: Any, node: ASTNode) -> Cell | None:
        """A member of a junction is a member of each of its values, which the analyzer checked one by one."""
        value = self.receiver(node)
        element = value.field(ELEMENT) if value is not None else None
        if node.children and node.children[0].type == ASTType.CALL_EXPRESSION:
            self.arguments(node.children[0], node.children[0].children)
        result = Cell()

        def visit(plan: Any) -> None:
            if isinstance(plan, ASTNode):
                part = plan.children[0] if plan.children else None
                if part is not None:
                    join(result.field(ELEMENT), self.descend(element, part, node))
            elif isinstance(plan, (list, tuple)):
                for item in plan:
                    visit(item)

        visit(node.metadata["junction_member_plan"])
        return result

    def call_indexed(self: Any, node: ASTNode, children: Sequence[ASTNode]) -> Cell | None:
        """Call one member of a junction of functions."""
        receiver = node.metadata["junction_callable_receiver_expression"]
        value = self.expression(receiver)
        arguments = self.arguments(node, children)
        kind = self.type_of(receiver)
        result = None
        for member in kind.members if isinstance(kind, JunctionType) else (kind,):
            called = value.collapse() if value is not None else None
            part = self.call_value(called, member, arguments, node, "a function of the junction")
            result = join(result, part)
        return result


__all__ = ["MemberScannerMixin"]
