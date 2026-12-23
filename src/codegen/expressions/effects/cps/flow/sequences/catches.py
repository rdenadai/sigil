"""Catch clauses in CPS sequences.

A failed `try` leaves its LLVM function with a call of the function that holds the catch clauses, so each clause is
emitted once however many `try` expressions the protected block has. The code after the statement has its own function
too, which the protected block and every clause call.
"""

from itertools import count

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import ClassType, ResultType
from src.parser.schema import ASTNode, ASTType

_HIDDEN = ".sigil.effect.hidden."
_NAMES = count()
_PIPELINE_ERROR = ClassType("PipelineError")


def _cps_hide_names(self, names):
    """Keep the variables that a block of a `try` is about to hide, for the code outside the statement."""
    if not self._cps_keeps_hidden:
        return
    for name in names:
        if name in self._locals and name not in self._cps_shared_names:
            hidden = f"{_HIDDEN}{next(_NAMES)}.{name}"
            self._locals[hidden] = self._locals[name]
            self._local_semantic_types[hidden] = self._local_semantic_types[name]


def _cps_show_names(self, scope):
    """Forget the variables hidden since `scope` was the set of visible ones."""
    for name in [name for name in self._locals if name.startswith(_HIDDEN) and name not in scope]:
        del self._locals[name], self._local_semantic_types[name]


def _cps_try_variables(self, statements):
    """Return the variables, by type, that a `try` block declares and that the code after it still sees."""
    variables = {}
    for statement in statements:
        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            variables[statement.value.name] = self._node_semantic_type(statement)
        elif statement.type == ASTType.DESTRUCTURING_DECLARATION:
            for leaf in self._nodes([statement.children[1]]):
                if leaf.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN} and leaf.value != "_":
                    variables[str(leaf.value)] = self._node_semantic_type(leaf)
        elif statement.type == ASTType.TRY_STATEMENT:
            variables.update(self._cps_try_variables(statement.value))
    return variables


def _names_read(nodes):
    """Return every name in `nodes`; a member access and a call name their variable in their value."""
    names, pending = set(), list(nodes)
    while pending:
        node = pending.pop()
        nested = node.value if isinstance(node.value, list) else (node.value,)
        names.update(value for value in nested if isinstance(value, str))
        receiver = node.metadata.get("junction_receiver_expression")
        pending.extend(child for child in (*nested, *node.children, receiver) if isinstance(child, ASTNode))
    return names


def _outer_slots(self, outer):
    """Return the slots of the variables in `outer`, past the ones that hide them here."""
    slots = {name: slot for name, slot in self._locals.items() if name in outer}
    hidden = set()
    for name, slot in self._locals.items():
        source = name.rpartition(".")[2]
        if name.startswith(_HIDDEN) and name not in outer and source in outer and source not in hidden:
            hidden.add(source)
            slots[source] = slot
    return slots


def _cps_catch_supported(self, statement, suffix, names, *, result_type, allow_fallthrough, allow_break, types):
    if (
        not isinstance(result_type, ResultType)
        # The runtime owns a PipelineError, so a frame only keeps its address.
        or not (self._cps_supported_operation_result(result_type.error) or result_type.error == _PIPELINE_ERROR)
        or any(clause.type != ASTType.CATCH_CLAUSE for clause in statement.children)
    ):
        return False
    regions = [(statement.value, names, types)]
    declared = self._cps_try_variables(statement.value)
    names, types = names | declared.keys(), {**types, **declared}
    for clause in statement.children:
        pattern = self._catch_payload_pattern(clause.value)
        bindings = self._pattern_binding_names(pattern)
        kinds = {name: self._match_binding_type(pattern, name, result_type.error) for name in bindings}
        regions.append((clause.children, names | set(bindings), {**types, **kinds}))
    return all(
        self._cps_sequence_supported(
            body,
            set(visible),
            result_type=result_type,
            allow_fallthrough=allow_fallthrough or bool(suffix),
            allow_break=allow_break,
            types=dict(kinds),
        )
        for body, visible, kinds in regions
    ) and (
        not suffix
        or self._cps_sequence_supported(
            suffix,
            names.copy(),
            result_type=result_type,
            allow_fallthrough=allow_fallthrough,
            allow_break=allow_break,
            types=types.copy(),
        )
    )


def _cps_catch_match(self, statement, error, error_type):
    """Return the `match` that runs the first clause whose pattern takes the error, or passes the error on."""
    arms = []
    for clause in statement.children:
        if clause.value is not None and clause.value.type == ASTType.RESULT_PATTERN and clause.value.value == "Ok":
            continue
        arms.append([self._catch_payload_pattern(clause.value), *clause.children])
    rethrow = ASTNode(ASTType.RETURN_STATEMENT, metadata={"cps_rethrow": error})
    arms.append([ASTNode(ASTType.WILDCARD_PATTERN), rethrow])
    subject = ASTNode(ASTType.IDENTIFIER, error, token=statement.token)
    self._synthetic_node_types[self._keep_synthetic_node(subject)] = error_type
    self._analysis["node_types"][self._keep_synthetic_node(subject)] = error_type
    return ASTNode(
        ASTType.MATCH_STATEMENT,
        subject,
        [ASTNode(ASTType.MATCH_ARM, children=children, metadata={"cps_arm": True}) for children in arms],
        statement.token,
    )


def emit_catch(self, statement, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue):
    pointer = ir.IntType(8).as_pointer()
    enclosing, quiet = self._cps_catch, self._cps_quiet_loop
    keeps_hidden, self._cps_keeps_hidden = self._cps_keeps_hidden, True
    error_type = self._cps_return_type.error
    saved_locals, saved_types = self._locals, self._local_semantic_types
    self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
    read = _names_read([*suffix, *statement.children])
    for name, kind in self._cps_try_variables(statement.value).items():
        # The code after the block and its catches see what it declares, set or not.
        if name in read and name not in self._locals:
            self._locals[name] = self._entry_alloca(self._llvm_type(kind), name)
            self._local_semantic_types[name] = kind
            self._track_managed_local(self._locals[name], kind)
            self._cps_shared_names.add(name)
    names = tuple(self._locals)
    outer = set(names)
    join = {"cleanup": cleanup, "parent_frame": parent_frame, "on_break": on_break, "on_continue": on_continue}

    def call(tail, frame, scope):
        continuation, passed = tail
        arguments = (frame if frame is not None else ir.Constant(pointer, None), *(scope[name] for name in passed))
        self._cps_return_join(continuation, arguments, frame, quiet)

    after = (
        self._emit_cps_conditional_tail(
            suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue, names=names, quiet=quiet
        )
        if suffix
        else None
    )

    def outside(action):
        """Run what follows the statement with the `catch` around it."""

        def leave(frame):
            protected, self._cps_catch = self._cps_catch, enclosing
            saved_locals, saved_types = self._locals, self._local_semantic_types
            self._locals = _outer_slots(self, outer)
            self._local_semantic_types = {name: types[name] for name in names}
            try:
                action(frame)
            finally:
                self._cps_catch = protected
                self._locals, self._local_semantic_types = saved_locals, saved_types

        return leave

    def resume_after(frame):
        if after is not None:
            call(after, frame, self._locals)
        else:
            self._emit_cps_sequence([], function, on_fallthrough, **{**join, "parent_frame": frame})

    types = dict(self._local_semantic_types)
    leave = outside(resume_after)
    leave_break = outside(on_break) if on_break is not None else None
    repeat = on_continue or on_fallthrough
    leave_continue = outside(repeat) if repeat is not None else None

    error = f".sigil.effect.catch.error.{len(self.module.globals)}"
    slot = self._entry_alloca(self._llvm_type(error_type), error)
    self._locals[error], self._local_semantic_types[error] = slot, error_type
    self._track_managed_local(slot, error_type)
    caught = self._emit_cps_conditional_tail(
        [_cps_catch_match(self, statement, error, error_type)],
        function,
        leave,
        cleanup,
        parent_frame,
        leave_break,
        leave_continue,
        names=(*names, error),
        quiet=quiet,
    )

    def catch(value, frame):
        self._builder.store(value, self._locals[error])
        call(caught, frame, {**_outer_slots(self, outer), error: self._locals[error]})

    self._cps_catch = catch
    try:
        self._emit_cps_sequence(
            statement.value,
            function,
            leave,
            cleanup=cleanup,
            parent_frame=parent_frame,
            on_break=leave_break,
            on_continue=leave_continue,
        )
    finally:
        self._cps_catch, self._cps_keeps_hidden = enclosing, keeps_hidden
        self._locals, self._local_semantic_types = saved_locals, saved_types
