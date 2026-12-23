"""Follow the specializations that concrete code requests until no body asks for a new one."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, RecordSymbol
from src.analyzer.type_parts import component_types, too_deep_to_specialize
from src.analyzer.types import ClassType, FunctionType, GenericType, RecordType, SemanticType, substitute_type
from src.module_graph import ModuleGraph, attach_filename
from src.parser import ASTNode, ASTType
from src.specialization.nodes import _walk_ast_nodes, _walk_default_nodes
from src.specialization.types import _contains_type_parameter

_CALLABLE_NODES = {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
type Arguments = tuple[SemanticType, ...]


@dataclass(slots=True)
class _Body:
    """The part of a generic body that depends on its type arguments."""

    # Each open class or record type, with the first node that needs it.
    types: list[tuple[GenericType, ASTNode]]
    calls: list[ASTNode]


def requests_specialization(node: ASTNode) -> bool:
    """Tell whether a node may name a specialization besides the ones in its type."""
    metadata = node.metadata
    return bool(
        "static_receiver" in metadata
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
        self._pending: list[tuple[str, str | None, dict[str, SemanticType]]] = []
        self._functions: set[tuple[str, Arguments]] = set()
        # Insertion order decides the order of the generated code, so sets of types would change it between runs.
        self._classes: dict[str, dict[Arguments, None]] = {}
        self._methods: dict[str, dict[tuple[str, Arguments], None]] = {}
        self._records: set[tuple[str, Arguments]] = set()
        self._method_slots: dict[str, dict[str, dict[Arguments, str]]] = {}
        for module_name, unit in graph.modules.items():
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

    def _request_generic(self, module: str, kind: GenericType, origin: ASTNode | None) -> None:
        name, arguments = kind.base.name, tuple(kind.arguments)
        if isinstance(kind.base, RecordType):
            self._request_record(module, name, arguments, origin)
            return
        target = self.owners.get(name)
        if target is None or arguments in self._classes.get(name, ()):
            return
        owner, source_name, symbol = target
        if not isinstance(symbol, ClassSymbol):
            return
        if any(_contains_type_parameter(argument) for argument in arguments):
            return
        self._reject_growth(module, symbol.name, arguments, origin)
        self._classes.setdefault(name, {})[arguments] = None
        self._show_classes(owner, arguments)
        specializations = self.analyses[owner].setdefault("module_class_specializations", {})
        specializations.setdefault(source_name, set()).add(arguments)
        bindings = dict(zip(symbol.type_parameters, arguments, strict=True))
        self._pending.append((name, None, bindings))
        for method_name, method_arguments in self._methods.get(name, ()):
            self._push_method(name, symbol, method_name, method_arguments, bindings)

    def _request_record(self, module: str, name: str, arguments: Arguments, origin: ASTNode | None) -> None:
        target = self.record_owners.get(name)
        if target is None or (name, arguments) in self._records:
            return
        if any(_contains_type_parameter(argument) for argument in arguments):
            return
        owner, symbol = target
        self._reject_growth(module, symbol.name, arguments, origin)
        self._records.add((name, arguments))
        self.analyses[owner].setdefault("module_record_specializations", {}).setdefault(symbol.name, set()).add(
            arguments
        )
        bindings = dict(zip(symbol.type_parameters, arguments, strict=True))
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
        if (codegen_name, arguments) in self._functions or any(_contains_type_parameter(item) for item in arguments):
            return
        owner, source_name, symbol = target
        self._reject_growth(module, symbol.name, arguments, origin)
        self._functions.add((codegen_name, arguments))
        self._show_classes(owner, arguments)
        specializations = self.analyses[owner].setdefault("module_generic_specializations", {})
        specializations.setdefault(source_name, {})[arguments] = signature
        self._pending.append((codegen_name, None, dict(zip(symbol.type_parameters, arguments, strict=True))))

    def _show_classes(self, module: str, arguments: Arguments) -> None:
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

    def request_call(self, module: str, call: ASTNode, bindings: dict[str, SemanticType]) -> None:
        """Request what one call, or one function used as a value, needs with these type arguments."""
        self._request_methods(module, call, bindings)
        if "static_receiver" in call.metadata:
            # `Box[int32].zero()` names a class that no expression has as its type.
            self.request_type(module, substitute_type(call.metadata["static_receiver"], bindings), call)
        if call.type not in _CALLABLE_NODES:
            return
        defaults = {
            name: substitute_type(kind, bindings)
            for name, kind in call.metadata.get("default_type_substitutions", {}).items()
        }
        node_types = self.analyses[module]["node_types"]
        for default, omitted in zip(
            call.metadata.get("bound_arguments", ()), call.metadata.get("bound_argument_defaults", ()), strict=False
        ):
            if omitted:
                for nested, nested_bindings in _walk_default_nodes(default, defaults):
                    if (kind := node_types.get(id(nested))) is not None:
                        self.request_type(module, substitute_type(kind, nested_bindings), call)
                    self._request_target(module, nested, nested_bindings, call)
        self._request_target(module, call, bindings, call)

    def _request_target(self, module: str, node: ASTNode, bindings: dict[str, SemanticType], origin: ASTNode) -> None:
        arguments = node.metadata.get("resolved_type_arguments")
        signature = node.metadata.get("specialized_signature")
        name = node.metadata.get("codegen_name")
        if not arguments or signature is None or name is None:
            return
        concrete = tuple(substitute_type(argument, bindings) for argument in arguments)
        self.request_function(module, name, concrete, substitute_type(signature, bindings), origin)

    def _request_methods(self, module: str, call: ASTNode, bindings: dict[str, SemanticType]) -> None:
        for receiver, method, arguments, owner, slot_root in call.metadata.get(
            "junction_member_method_specializations", ()
        ):
            concrete = tuple(substitute_type(argument, bindings) for argument in arguments)
            self._request_method(module, receiver, method, concrete, owner, slot_root, call)
        owner = call.metadata.get("resolved_method_owner")
        receiver = call.metadata.get("receiver_class")
        arguments = call.metadata.get("resolved_type_arguments")
        if call.type == ASTType.CALL_EXPRESSION and owner and arguments and isinstance(receiver, str):
            concrete = tuple(substitute_type(argument, bindings) for argument in arguments)
            self._request_method(
                module, receiver, str(call.value), concrete, owner, call.metadata.get("virtual_slot_root"), call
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
    ) -> None:
        """Request a generic method for its class and every subclass, which all have a slot for it."""
        self._reject_growth(module, method_name, arguments, origin)
        if any(_contains_type_parameter(argument) for argument in arguments):
            return
        receiver_target = self._class_target(receiver_name)
        if receiver_target is None or not isinstance(receiver_target[2], ClassSymbol):
            return
        receiver_module, receiver_source, receiver = receiver_target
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
        owner_target = self._class_target(owner.codegen_name or owner.name)
        if owner_target is None:
            return
        root = slot_root or owner.name
        self._record_method_slot(receiver_module, receiver_source, method_name, arguments, root)
        self._record_method_slot(owner_target[0], owner_target[1], method_name, arguments, root)
        local = self.analyses[module]["symbols"].get(receiver_source) is receiver
        caller_class = receiver_source if local else receiver.codegen_name or receiver_source
        self._record_method_slot(module, caller_class, method_name, arguments, root)
        owner_key = owner.codegen_name or owner.name
        for name, (candidate_module, candidate_name, candidate) in self.owners.items():
            if not isinstance(candidate, ClassSymbol):
                continue
            if owner_key not in {
                base.codegen_name or base.name for base in (candidate, *candidate.base_symbols.values())
            }:
                continue
            self._method_slots.setdefault(name, {}).setdefault(method_name, {})[arguments] = root
            self._record_method_slot(candidate_module, candidate_name, method_name, arguments, root)
            if candidate_module != module:
                self._record_method_slot(module, name, method_name, arguments, root)
        requested = self._methods.setdefault(owner_key, {})
        if (method_name, arguments) in requested:
            return
        requested[method_name, arguments] = None
        class_arguments = self._classes.get(owner_key, ()) if owner.type_parameters else ((),)
        for concrete in tuple(class_arguments):
            bindings = dict(zip(owner.type_parameters, concrete, strict=True))
            self._push_method(owner_key, owner, method_name, arguments, bindings)

    def _record_method_slot(
        self, module: str, class_name: str, method_name: str, arguments: Arguments, root: str
    ) -> None:
        analysis = self.analyses[module]
        specializations = analysis.setdefault("module_class_method_specializations", {})
        specializations.setdefault(class_name, {}).setdefault(method_name, set()).add(arguments)
        roots = analysis.setdefault("module_class_method_slot_roots", {})
        roots.setdefault(class_name, {}).setdefault(method_name, {})[arguments] = root

    def _push_method(
        self, key: str, symbol: ClassSymbol, name: str, arguments: Arguments, bindings: dict[str, SemanticType]
    ) -> None:
        names = symbol.methods[name].type_parameters
        self._pending.append((key, name, {**bindings, **dict(zip(names, arguments, strict=True))}))

    def run(self) -> None:
        """Process every requested body, and every body those request."""
        while self._pending:
            # The newest request comes first, so types that grow reach the limit before other work piles up.
            key, method_name, bindings = self._pending.pop()
            module = self.owners[key][0]
            body = self._bodies.get((key, method_name))
            if body is None:
                body = self._bodies[key, method_name] = self._body(key, method_name)
            for kind, origin in body.types:
                self.request_type(module, substitute_type(kind, bindings), origin)
            for call in body.calls:
                self.request_call(module, call, bindings)

    def _body(self, key: str, method_name: str | None) -> _Body:
        """Collect what a function, a class without its generic methods, or one generic method uses."""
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
        types: dict[GenericType, ASTNode] = {}
        calls = []
        node_types = self.analyses[module]["node_types"]
        for item in _walk_ast_nodes({"body": nodes}):
            if (kind := node_types.get(id(item))) is not None:
                signatures.append((kind, item))
            if requests_specialization(item):
                calls.append(item)
        for kind, item in signatures:
            for part in component_types(kind):
                if (
                    isinstance(part, GenericType)
                    and isinstance(part.base, (ClassType, RecordType))
                    and _contains_type_parameter(part)
                    and (part not in types or _position(item) < _position(types[part]))
                ):
                    types[part] = item
        return _Body(list(types.items()), calls)

    def record_visible_method_slots(self) -> None:
        """Give each module the slots of the classes it can reach through its imports."""
        for analysis in self.analyses.values():
            pending = list(analysis["symbols"].values())
            seen: set[int] = set()
            while pending:
                symbol = pending.pop()
                if id(symbol) in seen:
                    continue
                seen.add(id(symbol))
                if isinstance(symbol, ClassSymbol):
                    local = analysis["symbols"].get(symbol.name) is symbol
                    class_name = symbol.name if local else symbol.codegen_name or symbol.name
                    for method_name, roots in self._method_slots.get(symbol.codegen_name or symbol.name, {}).items():
                        specializations = analysis.setdefault("module_class_method_specializations", {})
                        specializations.setdefault(class_name, {}).setdefault(method_name, set()).update(roots)
                        slot_roots = analysis.setdefault("module_class_method_slot_roots", {})
                        slot_roots.setdefault(class_name, {}).setdefault(method_name, {}).update(roots)
                    pending.extend(symbol.base_symbols.values())
                elif members := getattr(symbol, "members", None):
                    pending.extend(members.values())
