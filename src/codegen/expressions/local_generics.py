"""Lower generic functions declared in a body: one closure for each specialization that the body needs."""

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.parser.schema import ASTNode, ASTType
from src.specialization.types import _contains_type_parameter, type_arguments_key


class LocalGenericsCodegenMixin:
    def _emit_local_generic_function(self: Any, node: ASTNode) -> None:
        """Store a closure in a local for each specialization, so that inner functions can capture it."""
        declaration = node.value
        # Name local functions in emission order so the IR is the same on every run.
        local_name = self._module_symbol_name(f"{declaration.name}.local.{self._generic_local_count}")
        self._generic_local_count += 1
        # Another specialization of the body around it may have left names behind.
        for key in [key for key in self._generic_local_names if key[0] == id(node)]:
            del self._generic_local_names[key]
        previous = self._type_substitutions
        specializations = []
        for arguments in self._local_generic_arguments(node):
            bindings = {**previous, **dict(zip(declaration.type_parameters, arguments, strict=True))}
            signature = self._substitute_type(self._analysis["node_types"][id(node)], bindings)
            name = self._specialized_function_name(local_name, arguments)
            # Declared first: the bodies can call each other.
            ir.Function(self.module, self._callable_function_type(signature), name=name)
            self._generic_local_names[id(node), arguments] = name, signature
            specializations.append((name, signature, bindings))
        values = []
        for name, signature, bindings in specializations:
            self._type_substitutions = bindings
            try:
                values.append(self._emit_local_function(node, signature=signature, function_name=name))
            finally:
                self._type_substitutions = previous
        for (name, signature, _), value in zip(specializations, values, strict=True):
            slot = self._entry_alloca(self._llvm_type(signature), name)
            self._builder.store(value, slot)
            self._locals[name] = slot
            self._local_semantic_types[name] = signature
            self._track_managed_local(slot, signature)

    def _local_generic_arguments(self: Any, node: ASTNode) -> list[tuple]:
        """The type arguments that the enclosing body, as specialized now, needs of a generic local function."""
        requested = self._analysis.get("local_generic_specializations")
        if requested is not None:
            names = node.metadata["enclosing_type_parameters"]
            enclosing = tuple((name, self._type_substitutions[name]) for name in names)
            found = requested.get(id(node), {}).get(enclosing, ())
        else:  # One module compiled without a module graph: only its direct calls count.
            called = {
                tuple(self._substitute_type(argument, self._type_substitutions) for argument in arguments)
                for call in self._nodes(self._ast)
                if call.metadata.get("function_declaration_id") == id(node)
                and (arguments := call.metadata.get("resolved_type_arguments"))
            }
            found = [arguments for arguments in called if not any(map(_contains_type_parameter, arguments))]
        return sorted(found, key=type_arguments_key)

    def _generic_local_name(self: Any, node: ASTNode) -> str | None:
        """Name the local that holds the closure which a call or a value of a generic local function means."""
        if not node.metadata.get("local_function") or not node.metadata.get("resolved_type_arguments"):
            return None
        arguments = tuple(
            self._substitute_type(argument, self._type_substitutions)
            for argument in node.metadata["resolved_type_arguments"]
        )
        found = self._generic_local_names.get((node.metadata["function_declaration_id"], arguments))
        return found[0] if found is not None else None

    def _generic_local_closure(self: Any, node: ASTNode) -> ir.Value | None:
        name = self._generic_local_name(node)
        if name in self._locals:
            return self._builder.load(self._locals[name], name="generic_local_closure")
        if name not in self._active_captures:
            return None
        environment, _, index = self._active_captures[name]
        field = self._builder.gep(
            environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
        )
        return self._builder.load(field, name="generic_local_closure")

    def _closure_body_nodes(self: Any, node: ASTNode) -> list[ASTNode]:
        """The nodes of the body of a closure, with the defaults that its calls omit: it evaluates them too."""
        nodes: list[ASTNode] = []
        pending: list[object] = [node.children]
        while pending:
            for inner in self._nodes(pending.pop()):
                nodes.append(inner)
                # The condition of an `if` or a loop and the body of a `try` are values; a match gives its own.
                if inner.type not in {ASTType.MATCH_EXPRESSION, ASTType.MATCH_STATEMENT} and isinstance(
                    inner.value, (ASTNode, list, tuple)
                ):
                    pending.append(inner.value)
        seen: set[int] = set()
        for call in nodes:
            for default in self._omitted_defaults(call):
                if id(default) not in seen:
                    seen.add(id(default))
                    nodes.extend(self._nodes(default))
        return nodes

    @staticmethod
    def _omitted_defaults(call: ASTNode) -> list[ASTNode]:
        """The defaults that a call evaluates in its own scope."""
        omitted = call.metadata.get("bound_argument_defaults")
        if not omitted or not any(omitted):
            return []
        return [default for default, used in zip(call.metadata["bound_arguments"], omitted, strict=True) if used]

    def _generic_local_captures(self: Any, nodes: list[ASTNode], own: int | None = None) -> set[str]:
        """The locals for the generic local functions that a body uses; nested generic bodies may need any of them."""
        used = {node.metadata.get("function_declaration_id") for node in nodes if node.metadata.get("local_function")}
        return {
            name
            for (declaration, _), (name, _) in self._generic_local_names.items()
            if declaration in used
            and declaration != own
            and (name in self._local_semantic_types or name in self._active_captures)
        }

    def _bind_own_closure(
        self: Any, node: ASTNode, body_nodes: list[ASTNode], environment: ir.Value, function: ir.Function
    ) -> None:
        """Let the body of a local function, and the functions in it, use the function as a value they can capture."""
        closures = {}
        for (declaration, _), (name, kind) in self._generic_local_names.items():
            if declaration == id(node):
                # Every specialization captures the same locals, so one environment serves them all.
                closures[name] = self.module.globals[name], kind
        if not node.value.type_parameters and any(
            inner.metadata.get("function_declaration_id") == id(node)
            for nested in body_nodes
            if nested.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}
            for inner in self._nodes(nested.children)
        ):
            # Not `signature`: the body of an async function returns the result, not the Task.
            kind = self._substitute_type(self._analysis["node_types"][id(node)], self._type_substitutions)
            closures[node.value.name] = function, kind
        for name, (own, kind) in closures.items():
            closure = self._builder.insert_value(ir.Constant(self._callable_value_type(kind), None), own, 0)
            slot = self._builder.alloca(closure.type, name=name)
            self._builder.store(self._builder.insert_value(closure, environment, 1, name="own_closure"), slot)
            self._locals[name] = slot
            self._local_semantic_types[name] = kind
