"""Lower a handler clause as a function with effects.

The function takes the request that the clause handles, the environment that the handler shares with every run of its
clauses, and the arguments of the operation. In it, `resume` suspends like an operation: the dispatch loop runs the
resumed computation and calls the rest of the clause with its result. `abort` returns a value that ends the handle.
"""

from dataclasses import replace

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import FunctionType
from src.codegen.expressions.effects.frame_types import ENVIRONMENT, REQUEST
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue

from .frames import ClauseFrameCPSCodegenMixin

_REQUEST = ".sigil.effect.request"
# A clause cannot resume from these: they are functions of their own.
_OWN_RESUMES = {ASTType.LAMBDA_EXPRESSION, ASTType.FUNCTION_DECLARATION}


def _resumes(node):
    """Report a `resume` of the clause that holds `node`."""
    pending = [node]
    while pending:
        current = pending.pop()
        if current.type == ASTType.RESUME_EXPRESSION:
            return True
        if current.type == ASTType.HANDLE_EXPRESSION:
            pending.append(current.children[0])
        elif current.type not in _OWN_RESUMES:
            nested = current.value if isinstance(current.value, (list, tuple)) else (current.value,)
            receiver = current.metadata.get("junction_receiver_expression")
            pending.extend(child for child in (*nested, *current.children, receiver) if isinstance(child, ASTNode))
    return False


class ClauseCPSCodegenMixin(ClauseFrameCPSCodegenMixin):
    # The environments whose variables the current function reads in place: the local that holds each one, its
    # layout, and the index and type of each variable. A later one may hold the local of an earlier one.
    _cps_environments: tuple = ()

    def _cps_environment_names(self):
        return {name for _, _, fields in self._cps_environments for name in fields}

    def _cps_clause_holders(self):
        """Return the locals that a clause reads without naming them: its request and its environments."""
        return {self._cps_request, *(holder for holder, _, _ in self._cps_environments)}

    def _cps_frame_locals(self):
        """Return the locals that a frame must keep by value."""
        shared = self._cps_environment_names()
        return {name: slot for name, slot in self._locals.items() if name not in shared}

    def _cps_bind_environments(self):
        """Point the variables of each environment at its fields, in a function that has the frame locals."""
        zero = ir.Constant(ir.IntType(32), 0)
        for holder, layout, fields in self._cps_environments:
            environment = self._builder.bitcast(self._builder.load(self._locals[holder]), layout.as_pointer())
            for name, (index, kind) in fields.items():
                self._locals[name] = self._builder.gep(environment, (zero, ir.Constant(ir.IntType(32), index)))
                self._local_semantic_types[name] = kind

    def _cps_environment_parameter(self, layout, captures):
        """Return the names and types of the parameters that carry a handler environment, and the environments that a
        function with them can read."""
        if not captures:
            return [], [], ()
        holder = f".sigil.handler.environment.{len(self.module.globals)}"
        fields = {name: (index, kind) for index, (name, _, kind) in enumerate(captures)}
        environments = [(holder, layout, fields)]
        for outer in self._cps_environments:
            # The holder of an outer environment is a local of the frame, or a field of an environment inside it.
            if any(outer[0] in inner for _, _, inner in environments):
                environments.append(outer)
        return [holder], [ENVIRONMENT], tuple(environments)

    def _cps_enter_function(self, signature):
        """Start a function of a handler. It reads captured variables in the environment, not in the closure around."""
        outer = (
            getattr(self, "_current_effect_signature", None),
            self._active_captures,
            getattr(self, "_recursive_functions", {}),
        )
        self._current_effect_signature, self._active_captures, self._recursive_functions = signature, {}, {}
        return outer

    def _cps_leave_function(self, outer):
        self._current_effect_signature, self._active_captures, self._recursive_functions = outer

    def _cps_clause_operation(self, clause):
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        return effect.operations[clause.value[1]]

    def _cps_clause_body(self, clause):
        """Return the statements of a clause where each `resume` is an operation of the function it becomes."""
        # The copied nodes hold their types, which depend on the type arguments of a generic function.
        bodies = clause.metadata.setdefault("cps_clause_bodies", {})
        key = frozenset(self._type_substitutions.items())
        if key not in bodies:
            _, resumed = self._cps_clause_operation(clause)
            statements = list(clause.children)
            if statements[-1].type != ASTType.RETURN_STATEMENT and clause.metadata.get("short_form"):
                statements[-1] = ASTNode(ASTType.RETURN_STATEMENT, None, [statements[-1]], statements[-1].token)
            bodies[key] = [
                self._rewrite_omitted_default_calls(self._cps_resume_operation(statement, resumed))
                for statement in statements
            ]
        return bodies[key]

    def _cps_resume_operation(self, node, operation_type):
        """Copy the path to each `resume` of this clause, which becomes a `perform`."""
        if not _resumes(node):
            return node
        if node.type == ASTType.HANDLE_EXPRESSION:
            computation = self._cps_resume_operation(node.children[0], operation_type)
            return self._cps_rebuild(node, children=[computation, *node.children[1:]])
        value = node.value
        if isinstance(value, ASTNode):
            value = self._cps_resume_operation(value, operation_type)
        elif isinstance(value, list) and any(isinstance(item, ASTNode) for item in value):
            items = [
                self._cps_resume_operation(item, operation_type) if isinstance(item, ASTNode) else item
                for item in value
            ]
            value = items if any(new is not old for new, old in zip(items, value, strict=True)) else value
        children = [
            self._cps_resume_operation(child, operation_type) if isinstance(child, ASTNode) else child
            for child in node.children
        ]
        if node.type == ASTType.RESUME_EXPRESSION:
            performed = ASTNode(
                ASTType.PERFORM_EXPRESSION, ("", "resume"), children, node.token, {"cps_resume": operation_type}
            )
            self._cps_surface_type(performed, self._node_semantic_type(node))
            return performed
        receiver = node.metadata.get("junction_receiver_expression")
        if isinstance(receiver, ASTNode):
            receiver = self._cps_resume_operation(receiver, operation_type)
        return self._cps_rebuild(node, value=value, children=children, receiver=receiver)

    def _cps_rebuild(self, node, *, value=None, children=None, receiver=None):
        value = node.value if value is None else value
        children = node.children if children is None else children
        held = node.metadata.get("junction_receiver_expression")
        receiver = held if receiver is None else receiver
        if (
            value is node.value
            and receiver is held
            and all(new is old for new, old in zip(children, node.children, strict=True))
        ):
            return node
        metadata = dict(node.metadata)
        if receiver is not held:
            metadata["junction_receiver_expression"] = receiver
        if "bound_arguments" in metadata:
            # A call emits its arguments from this list.
            replaced = {id(old): new for old, new in zip(node.children, children, strict=True)}
            metadata["bound_arguments"] = [replaced.get(id(item), item) for item in metadata["bound_arguments"]]
        rebuilt = ASTNode(node.type, value, list(children), node.token, metadata)
        kind = self._node_semantic_type(node)
        if kind is not None:
            self._cps_surface_type(rebuilt, kind)
        return rebuilt

    def _emit_cps_clause(self, clause, result_type, layout, captures):
        """Emit a clause as `outcome (request, environment)`, or return None for an unsupported shape."""
        pointer = ir.IntType(8).as_pointer()
        arguments, _ = self._cps_clause_operation(clause)
        number = len(self.module.globals)
        names, kinds, environments = self._cps_environment_parameter(layout, captures)
        names, kinds = [_REQUEST + f".{number}", *names], [REQUEST, *kinds]
        names.extend(clause.value[2])
        # A clause may leave out the arguments that it does not use.
        kinds.extend(arguments[: len(clause.value[2])])
        name = self._module_symbol_name(f".sigil.effect.clause.{number}")
        signature = FunctionType(name, tuple(kinds), result_type, effects=frozenset({"resume"}))
        body = ir.Function(self.module, self._callable_function_type(signature), name=f"{name}.body")
        body.linkage = "private"
        source = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(body.name, [ASTTypeValue(item, None) for item in names], None),
            self._cps_clause_body(clause),
            clause.token,
            {"cps_clause": names[0], "cps_environments": environments},
        )
        effects = self._cps_clause_outward_effects(clause.children)
        effects |= getattr(getattr(self, "_current_effect_signature", None), "effects", frozenset())
        outer = self._cps_enter_function(replace(signature, effects=effects))
        try:
            if not (
                self._emit_sequence_cps_entry(source, body, signature)
                or self._emit_normalized_cps_entry(source, body, signature, 1)
            ):
                ir.IRBuilder(body.append_basic_block("entry")).unreachable()  # Nothing calls it.
                return None
        finally:
            self._cps_leave_function(outer)
        function = ir.Function(self.module, ir.FunctionType(body.function_type.return_type, (pointer, pointer)), name)
        function.linkage = "private"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        request, environment = function.args
        zero = ir.Constant(ir.IntType(32), 0)
        payload = builder.bitcast(
            request,
            ir.LiteralStructType((pointer, pointer, *map(self._result_payload_llvm_type, arguments))).as_pointer(),
        )
        passed = [ir.Constant(pointer, None), request, *((environment,) if captures else ())]
        for index in range(len(clause.value[2])):
            passed.append(builder.load(builder.gep(payload, (zero, ir.Constant(ir.IntType(32), 2 + index)))))
        outcome = builder.call(body, passed)
        builder.call(self._cps_clause_runtime()[1], (request,))
        builder.ret(outcome)
        return function

    def _emit_cps_resume(self, request_name, performed):
        """Run the computation that the clause handles until it ends or suspends again."""
        pointer = ir.IntType(8).as_pointer()
        operation_type = performed.metadata["cps_resume"]
        if self._type_substitutions:
            operation_type = self._substitute_type(operation_type, self._type_substitutions)
        argument = performed.children[0]
        value = self._cps_resume_value(argument, operation_type)
        self._cps_retain_resumed_argument(value, operation_type, argument)
        # The resumed computation owns the value: release what the argument owned besides it.
        self._drain_expression_temporaries()
        copied = self._cps_clone_request(self._builder.load(self._locals[request_name]))
        prefix = self._builder.bitcast(copied, ir.LiteralStructType((pointer, pointer)).as_pointer())
        callback = self._builder.load(self._cps_dispatch_field(prefix, 1))
        callback_type = ir.FunctionType(self._builder.function.function_type.return_type, (pointer, value.type))
        resumed = self._builder.call(self._builder.bitcast(callback, callback_type.as_pointer()), (copied, value))
        return resumed, copied

    def _cps_clone_request(self, request):
        """Copy the computation of a clause. It shares the variables of the functions around the handler."""
        pointer, size = ir.IntType(8).as_pointer(), ir.IntType(64)
        holders = [self._builder.load(self._locals[holder]) for holder, _, _ in self._cps_environments]
        outer = ir.Constant(pointer.as_pointer(), None)
        if holders:
            slots = self._entry_alloca(ir.ArrayType(pointer, len(holders)), "effect.outer", zero_initialize=False)
            for index, holder in enumerate(holders):
                self._builder.store(holder, self._builder.gep(slots, (ir.Constant(size, 0), ir.Constant(size, index))))
            outer = self._builder.bitcast(slots, pointer.as_pointer())
        clone = self._cps_clause_runtime()[0]
        return self._builder.call(clone, (request, outer, ir.Constant(size, len(holders))))

    def _cps_clause_outward_effects(self, statements):
        """Return the effects that statements perform and do not handle, with those of the defaults that they use."""
        effects = set()
        pending = list(statements)
        visited = set()
        while pending:
            node = pending.pop()
            if id(node) in visited:
                continue
            visited.add(id(node))
            if node.type == ASTType.HANDLE_EXPRESSION:
                effects |= self._cps_clause_outward_effects(node.children[:1]) - self._cps_handled_effects(node)
                pending.extend(node.children[1:])
                continue
            if node.type == ASTType.PERFORM_EXPRESSION and "cps_resume" not in node.metadata:
                effects.add(str(node.metadata.get("resolved_effect", node.value[0])))
            elif node.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
                effects |= self._cps_called_effects(node)
            elif node.type == ASTType.SAFE_MEMBER_EXPRESSION:
                access = node.metadata.get("safe_member_access")
                if access is not None and access.children:
                    effects |= self._cps_clause_safe_member_effects(access.children[0])
            nested = node.value if isinstance(node.value, (list, tuple)) else (node.value,)
            receiver = node.metadata.get("junction_receiver_expression")
            defaults = zip(
                node.metadata.get("bound_arguments") or (),
                node.metadata.get("bound_argument_defaults") or (),
                strict=False,
            )
            used = (argument for argument, omitted in defaults if omitted)
            pending.extend(item for item in (*nested, *node.children, receiver, *used) if isinstance(item, ASTNode))
        return effects

    def _cps_handled_effects(self, node):
        """Return the effects whose every operation has a clause in a `handle`."""
        handled = {}
        for clause in node.children[1:]:
            effect = str(clause.metadata.get("resolved_effect", clause.value[0]))
            handled.setdefault(effect, set()).add(str(clause.value[1]))
        return {name for name, operations in handled.items() if operations >= set(self._effect_symbol(name).operations)}

    def _cps_check_effects(self, effects, node):
        """Reject an effect that the function being emitted does not declare.

        Its callers know how to pass on only the declared ones, so a request of another one would stop the program.
        """
        missing = sorted(effects - self._cps_declared_effects - {"Blocking"})
        if missing:
            names = ", ".join(missing)
            raise self._unsupported_effect_code(f"Continuation lowering does not support the effect {names} here", node)

    def _cps_called_effects(self, node):
        """Return the effects of a call and of the defaults that it uses, whatever its arguments are.

        The lookup of a call that suspends as a whole declines arguments that suspend first, so it sees none here.
        """
        member = node.type == ASTType.CLASS_MEMBER_ACCESS
        call = node.children[0] if member and node.children else node
        if call.type != ASTType.CALL_EXPRESSION:
            return frozenset()
        bare = ASTNode(call.type, call.value, [], call.token, {**call.metadata, "bound_argument_defaults": ()})
        if member:
            metadata = {**node.metadata, "junction_receiver_expression": None}
            bare = ASTNode(node.type, node.value, [bare, *node.children[1:]], node.token, metadata)
        signature = self._runtime_cps_signature(bare)
        resolved = self._analyzed_member_effects(node) if member else frozenset()
        if signature is None:
            return resolved
        used = call.metadata.get("bound_argument_defaults")
        defaults = signature.default_effects
        if signature.parameter_names[:1] == ("self",):
            defaults = defaults[1:]
        # Without a list of the omitted arguments, any default may run.
        kept = defaults if used is None else [item for run, item in zip(used, defaults, strict=False) if run]
        return signature.effects.union(resolved, *(item for item in kept if item))

    def _cps_clause_safe_member_effects(self, member):
        owner = self._method_owner_symbol(member)
        symbol = owner.methods.get(str(member.value)) if isinstance(owner, ClassSymbol) else None
        method = member.metadata.get("specialized_signature") or getattr(symbol, "type", None)
        return method.effects if isinstance(method, FunctionType) else frozenset()
