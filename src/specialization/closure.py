"""Follow the specializations that concrete code requests until no body asks for a new one."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.analyzer.json_methods import JSON_STATIC, json_function
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, RecordSymbol
from src.analyzer.type_parts import arm_is_live, component_types, too_deep_to_specialize
from src.analyzer.types import ClassType, EnumType, FunctionType, GenericType, RecordType, SemanticType, substitute_type
from src.module_graph import ModuleGraph, attach_filename
from src.parser import ASTNode, ASTType
from src.parser.decorators.statements import DERIVE
from src.specialization.nodes import _walk_ast_nodes, method_slot
from src.specialization.types import _contains_type_parameter

_CALLABLE_NODES = {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.PIPE_EXPRESSION}
type Arguments = tuple[SemanticType, ...]
type Bindings = dict[str, SemanticType]


@dataclass(slots=True)
class _Body:
    """The part of a generic body that depends on its type arguments."""

    # Each open class, record or enum type, with the first node that needs it.
    types: list[tuple[SemanticType, ASTNode]]
    # Each call, with the match arms around it that not every specialization runs.
    calls: list[tuple[ASTNode, tuple[ASTNode, ...]]]


def constructor_defaults(symbol: ClassSymbol) -> list[ASTNode]:
    """Return the defaults of the constructor, which subclasses evaluate for the arguments that `super` leaves out."""
    constructor = symbol.methods.get("new")
    return (
        [default for default in getattr(constructor.type, "defaults", ()) if isinstance(default, ASTNode)]
        if constructor
        else []
    )


def requests_specialization(node: ASTNode) -> bool:
    """Tell whether a node may name a specialization besides the ones in its type."""
    metadata = node.metadata
    return bool(
        "static_receiver" in metadata
        or "json_receiver" in metadata
        or "static_type" in metadata
        or metadata.get("resolved_type_arguments")
        or metadata.get("junction_member_method_specializations")
        or any(metadata.get("bound_argument_defaults", ()))
    )


def _position(node: ASTNode) -> tuple[float, float]:
    return (node.token.line, node.token.column) if node.token is not None else (float("inf"), 0)


class SpecializationClosure:
    """A worklist over function bodies, class bodies, and generic methods of a module graph.

    A specialized class emits all its methods, so its request is also one for everything they use.
    """

    def __init__(self, graph: ModuleGraph, analyses: dict[str, Any]) -> None:
        self._graph = graph
        self.analyses = analyses
        self.owners: dict[str, tuple[str, str, FunctionSymbol | ClassSymbol]] = {}
        self.record_owners: dict[str, tuple[str, RecordSymbol]] = {}
        # Declarations with their decorators.
        self._declarations: dict[str, ASTNode] = {}
        self._bodies: dict[tuple[str, str | None], _Body] = {}
        self._pending: list[tuple[str, _Body, Bindings]] = []
        self._defaults: set[tuple[str, int, tuple[tuple[str, SemanticType], ...]]] = set()
        self._functions: set[tuple[str, Arguments]] = set()
        # Insertion order decides the order of the generated code, so sets of types would change it between runs.
        self._classes: dict[str, dict[Arguments, None]] = {}
        self._methods: dict[str, dict[tuple[str, Arguments], None]] = {}
        self._records: set[tuple[str, Arguments]] = set()
        self._local_functions: dict[int, tuple[str, ASTNode]] = {}
        self._local_bodies: dict[int, _Body] = {}
        # The type arguments of each generic local function, by its id() and the types of the enclosing parameters.
        self._local_arguments: dict[int, dict[tuple[tuple[str, SemanticType], ...], dict[Arguments, None]]] = {}
        # By slot: the type arguments of a generic method in the whole program. Every module gets the same table, so
        # that all of them give a method the same index in a vtable.
        self._method_arguments: dict[str, dict[Arguments, None]] = {}
        for analysis in analyses.values():
            analysis["generic_method_arguments"] = self._method_arguments
            analysis["local_generic_specializations"] = self._local_arguments
        for module_name, unit in graph.modules.items():
            for node_id, node in analyses[module_name].local_generic_functions.items():
                self._local_functions[node_id] = module_name, node
            symbols = analyses[module_name]["symbols"]
            for node in unit.ast.get("body", []):
                declaration = node
                while declaration.type == ASTType.DECORATOR:
                    declaration = declaration.children[0]
                if declaration.type == ASTType.FUNCTION_DECLARATION:
                    name = declaration.value.name
                elif declaration.type in {ASTType.CLASS_DECLARATION, ASTType.RECORD_DECLARATION}:
                    name = str(declaration.value)
                else:
                    continue
                symbol = symbols.get(name)
                key = getattr(symbol, "codegen_name", None) or name
                self._declarations[key] = node
                if isinstance(symbol, (FunctionSymbol, ClassSymbol)):
                    self.owners[key] = (module_name, name, symbol)
                elif isinstance(symbol, RecordSymbol):
                    self.record_owners[key] = (module_name, symbol)

    def request_type(self, module: str, semantic_type: SemanticType, origin: ASTNode | None = None) -> None:
        """Request the generic classes and records that a concrete type names."""
        for part in component_types(semantic_type):
            if isinstance(part, GenericType):
                self._request_generic(module, part, origin)
            elif isinstance(part, EnumType) and part.arguments:
                for variant in part.variants():
                    self._request_generic(module, part.variant(variant), origin)  # type: ignore[arg-type]

    def _request_generic(self, module: str, kind: GenericType, origin: ASTNode | None) -> None:
        name, arguments = kind.base.name, tuple(kind.arguments)
        if isinstance(kind.base, RecordType):
            self._request_record(module, name, arguments, origin)
            return
        target = self.owners.get(name)
        if target is None:
            return
        owner, source_name, symbol = target
        if not isinstance(symbol, ClassSymbol):
            return
        self._reject_growth(module, symbol.name, arguments, origin)
        if arguments in self._classes.get(name, ()) or any(map(_contains_type_parameter, arguments)):
            return
        self._classes.setdefault(name, {})[arguments] = None
        self.show_classes(owner, arguments)
        specializations = self.analyses[owner].setdefault("module_class_specializations", {})
        specializations.setdefault(source_name, set()).add(arguments)
        bindings = dict(zip(symbol.type_parameters, arguments, strict=True))
        self._pending.append((owner, self._body(name, None), bindings))
        for method_name, method_arguments in self._methods.get(name, ()):
            self._push_method(name, symbol, method_name, method_arguments, bindings)

    def _request_record(self, module: str, name: str, arguments: Arguments, origin: ASTNode | None) -> None:
        target = self.record_owners.get(name)
        if target is None:
            return
        owner, symbol = target
        self._reject_growth(module, symbol.name, arguments, origin)
        if (name, arguments) in self._records or any(map(_contains_type_parameter, arguments)):
            return
        self._records.add((name, arguments))
        self.analyses[owner].setdefault("module_record_specializations", {}).setdefault(symbol.name, set()).add(
            arguments
        )
        bindings = dict(zip(symbol.type_parameters, arguments, strict=True))
        declaration = symbol.declaration
        check = declaration.metadata.get("contract_check_symbol") if isinstance(declaration, ASTNode) else None
        if check is not None and any(name.value == "Default" for name in declaration.metadata.get(DERIVE, ())):
            # The derived `default` makes a record that no literal of the program shows.
            signature = substitute_type(check.type, bindings)
            self.request_function(module, check.codegen_name or check.name, arguments, signature, origin)
        for field in symbol.fields.values():
            self.request_type(module, substitute_type(field.type, bindings), origin)

    def request_function(
        self,
        module: str,
        codegen_name: str,
        arguments: Arguments,
        signature: FunctionType,
        origin: ASTNode | None = None,
    ) -> None:
        """Request one specialization of a generic function in the module that declares it."""
        target = self.owners.get(codegen_name)
        if target is None or not isinstance(target[2], FunctionSymbol) or not target[2].type_parameters:
            return
        owner, source_name, symbol = target
        self._reject_growth(module, symbol.name, arguments, origin)
        if (codegen_name, arguments) in self._functions or any(map(_contains_type_parameter, arguments)):
            return
        self._functions.add((codegen_name, arguments))
        self.show_classes(owner, arguments)
        specializations = self.analyses[owner].setdefault("module_generic_specializations", {})
        specializations.setdefault(source_name, {})[arguments] = signature
        bindings = dict(zip(symbol.type_parameters, arguments, strict=True))
        self._pending.append((owner, self._body(codegen_name, None), bindings))

    def show_classes(self, module: str, arguments: Arguments) -> None:
        """Let a module use the classes it gets as type arguments: a bounded `T` calls their methods."""
        visible = self.analyses[module].setdefault("module_class_symbols", {})
        for argument in arguments:
            for part in component_types(argument):
                if not isinstance(part, ClassType):
                    continue
                target = self.owners.get(part.name)
                if target is not None and target[0] != module:
                    visible[part.name] = target[2]

    def _reject_growth(self, module: str, name: str, arguments: Arguments, origin: ASTNode | None) -> None:
        """Stop when type arguments grow at each step, as in a `Box[T]` that builds a `Box[Box[T]]`."""
        if not any(too_deep_to_specialize(argument) for argument in arguments):
            return
        token = origin.token if origin is not None else None
        error = TypeMismatchError(
            f"Generic specialization of '{name}' recursively expands type arguments",
            token.line if token is not None else None,
            token.column if token is not None else None,
            code="E0379",
        )
        attach_filename(error, self._graph.modules[module].filename)
        raise error

    def request_call(self, module: str, call: ASTNode, bindings: Bindings) -> None:
        """Request what one call, or one function used as a value, needs with these type arguments."""
        self._request_methods(module, call, bindings)
        if "static_receiver" in call.metadata:
            # `Box[int32].zero()` names a class that no expression has as its type.
            self.request_type(module, substitute_type(call.metadata["static_receiver"], bindings), call)
        self._request_json(module, call, bindings)
        if call.type not in _CALLABLE_NODES:
            return
        defaults = {
            name: substitute_type(kind, bindings)
            for name, kind in call.metadata.get("default_type_substitutions", {}).items()
        }
        for default, omitted in zip(
            call.metadata.get("bound_arguments", ()), call.metadata.get("bound_argument_defaults", ()), strict=False
        ):
            if omitted:
                self._request_default(module, default, defaults, call)
        self._request_target(module, call, bindings, call)

    def _request_json(self, module: str, call: ASTNode, bindings: Bindings) -> None:
        """Request the function that `T.from_json(value)`, `T.from_row(row)` or `value.to_json()` calls for a type that is no class."""
        kind, method = call.metadata.get("json_receiver"), "to_json"
        if kind is None:
            kind = call.metadata.get("static_type")
            method = "" if kind is None else str(call.children[0].value)
        if kind is None or method not in {"to_json", *JSON_STATIC}:
            return
        target = json_function(substitute_type(kind, bindings), method)
        if target is None or (owner := self.owners.get(target[0])) is None:
            return
        symbol = owner[2]
        signature = substitute_type(symbol.type, dict(zip(symbol.type_parameters, target[1], strict=True)))
        self.request_function(module, *target, signature, call)  # type: ignore[arg-type]

    def request_constructor(self, module: str, symbol: ClassSymbol) -> None:
        """Request what the constructor defaults of a class that is not generic use."""
        for default in constructor_defaults(symbol):
            self._request_default(module, default, {}, default)

    def _request_default(self, module: str, default: ASTNode, bindings: Bindings, call: ASTNode) -> None:
        """Request what the default of an omitted argument uses, with the type arguments of the called declaration."""
        arguments = tuple(bindings.values())
        self._reject_growth(module, str(call.value), arguments, call)
        key = module, id(default), tuple(bindings.items())
        if key in self._defaults or any(map(_contains_type_parameter, arguments)):
            return
        self._defaults.add(key)
        self._pending.append((module, self._collect(module, [default], []), bindings))

    def _request_target(self, module: str, node: ASTNode, bindings: Bindings, origin: ASTNode) -> None:
        arguments = node.metadata.get("resolved_type_arguments")
        signature = node.metadata.get("specialized_signature")
        name = node.metadata.get("codegen_name")
        if not arguments or signature is None:
            return
        concrete = tuple(substitute_type(argument, bindings) for argument in arguments)
        if node.metadata.get("local_function"):
            self._request_local(node.metadata["function_declaration_id"], concrete, bindings, origin)
        if name is None:
            return
        self.request_function(module, name, concrete, substitute_type(signature, bindings), origin)

    def _request_local(self, declaration: int, arguments: Arguments, bindings: Bindings, origin: ASTNode) -> None:
        """Request a generic local function for its arguments and those of the bodies around it."""
        module, declared = self._local_functions[declaration]
        node = declared
        while node.type == ASTType.DECORATOR:
            node = node.children[0]
        names = node.metadata["enclosing_type_parameters"]
        if any(name not in bindings for name in names):
            return  # The body around it is generic, and asks again for each of its own specializations.
        self._reject_growth(module, node.value.name, arguments, origin)
        enclosing = tuple((name, bindings[name]) for name in names)
        requested = self._local_arguments.setdefault(declaration, {}).setdefault(enclosing, {})
        if arguments in requested or any(map(_contains_type_parameter, arguments)):
            return
        requested[arguments] = None
        body = self._local_bodies.get(declaration)
        if body is None:
            signature = self.analyses[module]["node_types"][declaration]
            body = self._local_bodies[declaration] = self._collect(module, [declared], [(signature, node)])
        own = zip(node.value.type_parameters, arguments, strict=True)
        self._pending.append((module, body, {**dict(enclosing), **dict(own)}))

    def _request_methods(self, module: str, call: ASTNode, bindings: Bindings) -> None:
        for receiver, method, arguments, owner, slot_root in call.metadata.get(
            "junction_member_method_specializations", ()
        ):
            concrete = tuple(substitute_type(argument, bindings) for argument in arguments)
            self._request_method(module, receiver, method, concrete, owner, slot_root, call)
        owner = call.metadata.get("resolved_method_owner")
        receiver = call.metadata.get("receiver_class") or call.metadata.get("super_class")
        arguments = call.metadata.get("resolved_type_arguments")
        if call.type == ASTType.CALL_EXPRESSION and owner and arguments and isinstance(receiver, str):
            concrete = tuple(substitute_type(argument, bindings) for argument in arguments)
            self._request_method(
                module,
                receiver,
                str(call.value),
                concrete,
                owner,
                call.metadata.get("virtual_slot_root"),
                call,
                through_super="super_class" in call.metadata,
            )

    def _class_target(self, name: str):
        return self.owners.get(name) or next(
            (candidate for candidate in self.owners.values() if name in {candidate[1], candidate[2].name}), None
        )

    def _request_method(
        self,
        module: str,
        receiver_name: str,
        method_name: str,
        arguments: Arguments,
        owner_name: str | None,
        slot_root: str | None,
        origin: ASTNode,
        *,
        through_super: bool = False,
    ) -> None:
        """Request a generic method for its class and every subclass, which all have a slot for it."""
        self._reject_growth(module, method_name, arguments, origin)
        if any(_contains_type_parameter(argument) for argument in arguments):
            return
        receiver_target = self._class_target(receiver_name)
        if receiver_target is None or not isinstance(receiver_target[2], ClassSymbol):
            return
        receiver = receiver_target[2]
        method_owner = owner_name or receiver.name
        owner = next(
            (
                candidate
                for name, candidate in ((receiver.name, receiver), *receiver.base_symbols.items())
                if method_owner in {name, candidate.codegen_name}
            ),
            None,
        )
        if owner is None or method_name not in owner.methods:
            return
        if through_super:
            self._request_super(receiver, owner, method_name, arguments)
            return
        self._request_slot(slot_root or owner.method_roots(method_name)[0].unique_name, method_name, arguments)

    def _request_super(self, caller: ClassSymbol, owner: ClassSymbol, method_name: str, arguments: Arguments) -> None:
        """Request the method that `super` finds, which takes no slot.

        That is the next one after the class of the call, in its own order and in that of each subclass.
        """
        targets = {owner.unique_name: owner}
        for _, _, candidate in self.owners.values():
            if not isinstance(candidate, ClassSymbol) or candidate.name_of_base(caller) is None:
                continue
            order = [candidate, *candidate.base_symbols.values()]
            position = [base.unique_name for base in order].index(caller.unique_name)
            following = next((base for base in order[position + 1 :] if method_name in base.methods), owner)
            targets[following.unique_name] = following
        for key, target in targets.items():
            requested = self._method_arguments.setdefault(method_slot(f"super {key}", method_name), {})
            if arguments not in requested:
                requested[arguments] = None
                self._request_body(key, target, method_name, arguments)

    def _request_slot(self, root: str, method_name: str, arguments: Arguments) -> None:
        """Request the method of a slot, and its override in every subclass, since the object may be of any."""
        requested = self._method_arguments.setdefault(method_slot(root, method_name), {})
        if arguments in requested:
            return
        requested[arguments] = None
        for key, (_, _, candidate) in self.owners.items():
            if not isinstance(candidate, ClassSymbol):
                continue
            roots = [introduced.unique_name for introduced in candidate.method_roots(method_name)]
            if root not in roots:
                continue
            for other in roots:
                # A class with several bases fills the slots of all of them with one method.
                self._request_slot(other, method_name, arguments)
            if method_name not in candidate.methods:
                continue
            self._request_body(key, candidate, method_name, arguments)

    def _request_body(self, key: str, symbol: ClassSymbol, method_name: str, arguments: Arguments) -> None:
        """Request a generic method for every specialization of its class, now and later."""
        methods = self._methods.setdefault(key, {})
        if (method_name, arguments) in methods:
            return
        methods[method_name, arguments] = None
        self.show_classes(self.owners[key][0], arguments)
        for concrete in tuple(self._classes.get(key, ())) if symbol.type_parameters else ((),):
            bindings = dict(zip(symbol.type_parameters, concrete, strict=True))
            self._push_method(key, symbol, method_name, arguments, bindings)

    def _push_method(self, key: str, symbol: ClassSymbol, name: str, arguments: Arguments, bindings: Bindings) -> None:
        names = symbol.methods[name].type_parameters
        bindings = {**bindings, **dict(zip(names, arguments, strict=True))}
        self._pending.append((self.owners[key][0], self._body(key, name), bindings))

    def run(self) -> None:
        """Process every requested body, and every body those request."""
        while self._pending:
            # The newest request comes first, so types that grow reach the limit before other work piles up.
            module, body, bindings = self._pending.pop()
            for kind, origin in body.types:
                self.request_type(module, substitute_type(kind, bindings), origin)
            for call, arms in body.calls:
                if all(arm_is_live(arm, bindings) for arm in arms):
                    self.request_call(module, call, bindings)

    def _body(self, key: str, method_name: str | None) -> _Body:
        """Collect what a function, a class without its generic methods, or one generic method uses."""
        if (key, method_name) in self._bodies:
            return self._bodies[key, method_name]
        module, _, symbol = self.owners[key]
        node = self._declarations[key]
        signatures: list[tuple[SemanticType, ASTNode]] = []
        if isinstance(symbol, FunctionSymbol):
            nodes = [node]
            signatures.append((symbol.type, node))
        else:
            nodes = []
            while node.type == ASTType.DECORATOR:
                nodes.append(node.value)
                node = node.children[0]
            for member in node.children:
                method = symbol.methods.get(member.value.fn.name) if member.type == ASTType.CLASS_METHOD else None
                if method is None:
                    if method_name is None:
                        nodes.append(member)
                elif method.name == method_name or method_name is None and not method.type_parameters:
                    nodes.append(member)
                    signatures.append((method.type, member))
            if method_name is None:
                signatures.extend((base, node) for base in symbol.base_types)
                nodes.extend(constructor_defaults(symbol))
        body = self._bodies[key, method_name] = self._collect(module, nodes, signatures)
        return body

    def _collect(self, module: str, nodes: list[ASTNode], signatures: list[tuple[SemanticType, ASTNode]]) -> _Body:
        types: dict[SemanticType, ASTNode] = {}
        calls = []
        arms: dict[int, tuple[ASTNode, ...]] = {}
        node_types = self.analyses[module]["node_types"]
        for item in _walk_ast_nodes({"body": nodes}):
            if (kind := node_types.get(id(item))) is not None:
                signatures.append((kind, item))
            if item.metadata.get("needs"):
                for inner in _walk_ast_nodes({"body": [item]}):
                    arms[id(inner)] = (*arms.get(id(inner), ()), item)
            if requests_specialization(item):
                calls.append((item, arms.get(id(item), ())))
        for kind, item in signatures:
            for part in component_types(kind):
                if (
                    (
                        isinstance(part, EnumType)
                        or isinstance(part, GenericType)
                        and isinstance(part.base, (ClassType, RecordType))
                    )
                    and _contains_type_parameter(part)
                    and (part not in types or _position(item) < _position(types[part]))
                ):
                    types[part] = item
        return _Body(list(types.items()), calls)
