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
            pending.extend(child for child in (*nested, *current.children) if isinstance(child, ASTNode))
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

    def _cps_clause_operation(self, clause):
        effect = self._effect_symbol(str(clause.metadata.get("resolved_effect", clause.value[0])))
        return effect.operations[clause.value[1]]

    def _cps_clause_body(self, clause):
        """Return the statements of a clause where each `resume` is an operation of the function it becomes."""
        body = clause.metadata.get("cps_clause_body")
        if body is None:
            _, resumed = self._cps_clause_operation(clause)
            statements = list(clause.children)
            if statements[-1].type != ASTType.RETURN_STATEMENT and clause.metadata.get("short_form"):
                statements[-1] = ASTNode(ASTType.RETURN_STATEMENT, None, [statements[-1]], statements[-1].token)
            body = clause.metadata["cps_clause_body"] = [
                self._cps_resume_operation(statement, resumed) for statement in statements
            ]
        return body

    def _cps_resume_operation(self, node, operation_type):
        """Copy the path to each `resume` of this clause, which becomes a `perform`."""
        if not _resumes(node):
            return self._rewrite_omitted_default_calls(node)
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
        return self._cps_rebuild(node, value=value, children=children)

    def _cps_rebuild(self, node, *, value=None, children=None):
        value = node.value if value is None else value
        children = node.children if children is None else children
        if value is node.value and all(new is old for new, old in zip(children, node.children, strict=True)):
            return node
        metadata = dict(node.metadata)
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
        holder = f".sigil.handler.environment.{number}"
        names, kinds = [_REQUEST + f".{number}"], [REQUEST]
        environments = ()
        if captures:
            names.append(holder)
            kinds.append(ENVIRONMENT)
            fields = {name: (index, kind) for index, (name, _, kind) in enumerate(captures)}
            environments = (
                (holder, layout, fields),
                *(outer for outer in self._cps_environments if outer[0] in fields),
            )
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
        enclosing = getattr(self, "_current_effect_signature", None)
        self._current_effect_signature = replace(signature, effects=self._cps_clause_outward_effects(clause.children))
        try:
            if not (
                self._emit_sequence_cps_entry(source, body, signature)
                or self._emit_normalized_cps_entry(source, body, signature, 1)
            ):
                ir.IRBuilder(body.append_basic_block("entry")).unreachable()  # Nothing calls it.
                return None
        finally:
            self._current_effect_signature = enclosing
        function = ir.Function(self.module, ir.FunctionType(body.function_type.return_type, (pointer, pointer)), name)
        function.linkage = "private"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        request, environment = function.args
        zero = ir.Constant(ir.IntType(32), 0)
        payload = builder.bitcast(
            request, ir.LiteralStructType((pointer, pointer, *map(self._llvm_type, arguments))).as_pointer()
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
        copied = self._builder.call(self._cps_clause_runtime()[0], (self._builder.load(self._locals[request_name]),))
        prefix = self._builder.bitcast(copied, ir.LiteralStructType((pointer, pointer)).as_pointer())
        callback = self._builder.load(self._cps_dispatch_field(prefix, 1))
        callback_type = ir.FunctionType(self._builder.function.function_type.return_type, (pointer, value.type))
        resumed = self._builder.call(self._builder.bitcast(callback, callback_type.as_pointer()), (copied, value))
        return resumed, copied

    def _cps_clause_outward_effects(self, statements):
        effects = set()
        pending = list(statements)
        while pending:
            node = pending.pop()
            if node.type == ASTType.PERFORM_EXPRESSION and "cps_resume" not in node.metadata:
                effects.add(str(node.metadata.get("resolved_effect", node.value[0])))
            elif node.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
                called = self._cps_effectful_call(node)
                if called is not None:
                    effects |= called.effects
            elif node.type == ASTType.SAFE_MEMBER_EXPRESSION:
                access = node.metadata.get("safe_member_access")
                if access is not None and access.children:
                    effects |= self._cps_clause_safe_member_effects(access.children[0])
            nested = node.value if isinstance(node.value, (list, tuple)) else (node.value,)
            pending.extend(child for child in (*nested, *node.children) if isinstance(child, ASTNode))
        return effects

    def _cps_clause_safe_member_effects(self, member):
        owner = self._method_owner_symbol(member)
        symbol = owner.methods.get(str(member.value)) if isinstance(owner, ClassSymbol) else None
        method = member.metadata.get("specialized_signature") or getattr(symbol, "type", None)
        return method.effects if isinstance(method, FunctionType) else frozenset()
