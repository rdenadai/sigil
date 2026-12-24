"""Iterations that complete without suspending continue in their loop function.

Calling the loop function again for the next iteration would keep one native
frame per quiet iteration until the loop ends. The loop function instead
branches back to its head. A conditional whose arm performs emits the code
after it as a join function; when the loop function calls that join, the join
reports a repeat with the outcome tag `REPEATING` instead of calling the loop
function, and the loop function branches back. The tag never leaves the loop
function that owns the join.
"""

from dataclasses import dataclass, field

from llvmlite import ir  # type: ignore[import-untyped]

from src.codegen.expressions.effects.cps.dispatch.frames import REPEATING


@dataclass(eq=False)
class QuietLoop:
    function: ir.Function
    head: ir.Block
    frame: ir.Argument
    # Carried locals: name -> slot of the loop function.
    carried: dict
    # Managed tracking at the start of an iteration.
    snapshot: tuple
    # Join functions that may report a repeat: function -> {name: slot argument}.
    joins: dict = field(default_factory=dict)


class QuietLoopCPSCodegenMixin:
    _cps_quiet_loop = None

    def _cps_enter_quiet_loop(self, loop_function, head, frame, carried, snapshot):
        previous = self._cps_quiet_loop
        self._cps_quiet_loop = QuietLoop(loop_function, head, frame, carried, snapshot)
        return previous, self._cps_quiet_loop

    def _cps_quiet_slots(self, quiet, function, frame, names=()):
        """Return the loop slots reached from `function`, or None when a repeat must call the loop."""
        slots = quiet.carried if function is quiet.function else quiet.joins.get(function)
        if slots is None or frame is not (quiet.frame if function is quiet.function else function.args[0]):
            return None
        if any(
            slots.get(name) is None or self._locals.get(name) is not slots[name] for name in (*quiet.carried, *names)
        ):
            return None
        return slots

    def _cps_quiet_flag(self, quiet, frame, join, arguments):
        """Whether `join`, called from here with `arguments`, may report a repeat instead of calling the loop."""
        function = self._builder.function
        slots = self._cps_quiet_slots(quiet, function, frame)
        passed = dict(zip(quiet.joins[join], arguments[1:], strict=True))
        if slots is None or any(passed.get(name) is not slots[name] for name in quiet.carried):
            return ir.Constant(ir.IntType(1), 0)
        return ir.Constant(ir.IntType(1), 1) if function is quiet.function else function.args[-1]

    def _cps_quiet_join(self, quiet, join, names):
        """Record a join function that takes the repeat flag as its last argument."""
        quiet.joins[join] = dict(zip(names, join.args[1:-1], strict=True))

    def _cps_enter_loop(self, types, values):
        """Give the loop function its own copy of each variable that it receives."""
        for (name, semantic_type), value in zip(types.items(), values, strict=True):
            slot = self._entry_alloca(value.type, name)
            self._builder.store(self._cps_clause_acquire(value, semantic_type), slot)
            self._locals[name] = slot
            self._local_semantic_types[name] = semantic_type
            self._track_managed_local(slot, semantic_type)
        self._cps_bind_environments()

    def _cps_leave_loop_scope(self, names):
        """Leave the variables that an iteration declared: the code after it knows only `names`."""
        self._locals, self._local_semantic_types = self._cps_outer_scope(names)

    def _cps_loop_exit(
        self, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue, *, exits=1
    ):
        """Return an action that leaves a loop for the code after it, which every exit of the loop shares.

        `exits` counts the exits that each iteration has by itself: with several, nested loops share the way back
        to the enclosing loop too.
        """
        names = tuple(self._locals)
        tail = (
            self._emit_cps_conditional_tail(
                suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue
            )[0]
            if suffix or exits > 1
            else None
        )

        def leave(frame):
            self._cps_leave_loop_scope(names)
            if tail is None:
                self._emit_cps_sequence(
                    [],
                    function,
                    on_fallthrough,
                    cleanup=cleanup,
                    parent_frame=frame,
                    on_break=on_break,
                    on_continue=on_continue,
                )
                return
            parent = frame if frame is not None else ir.Constant(ir.IntType(8).as_pointer(), None)
            self._cps_return_join(tail, (parent, *(self._locals[name] for name in names)), frame, None)

        return leave

    def _cps_loop_branch_back(self, quiet, active_parent, updates=()):
        """Continue with the next iteration without a new native frame, when possible.

        In the loop function this branches back and returns True. In a join
        function that may report a repeat, it emits that report under the join's
        flag, leaves the builder where the loop function must be called, and
        returns False. Elsewhere it emits nothing and returns False.
        """
        function = self._builder.function
        if self._cps_quiet_slots(quiet, function, active_parent, (name for name, _ in updates)) is None:
            return False
        for name, value in updates:
            self._builder.store(value, self._locals[name])
        if function is quiet.function:
            self._cps_repeat_iteration(quiet)
            return True
        repeat = function.append_basic_block("effect_loop_repeat")
        call = function.append_basic_block("effect_loop_call")
        self._builder.cbranch(function.args[-1], repeat, call)
        self._builder.position_at_end(repeat)
        tracking = self._save_managed_tracking()
        self._release_cps_managed_locals()
        self._restore_managed_tracking(tracking)
        self._builder.ret(
            self._builder.insert_value(ir.Constant(function.function_type.return_type, None), REPEATING, 0)
        )
        self._builder.position_at_end(call)
        return False

    def _cps_return_join(self, join, arguments, frame, quiet):
        """Return the outcome of a join function, or repeat the loop in place when it reports so."""
        repeats = False
        if quiet is not None:
            flag = self._cps_quiet_flag(quiet, frame, join, arguments)
            arguments = (*arguments, flag)
            repeats = self._builder.function is quiet.function and flag.constant == 1
        result = self._builder.call(join, arguments)
        if repeats:
            self._cps_repeat_join_result(quiet, result)
        self._release_cps_managed_locals()
        self._builder.ret(result)

    def _cps_repeat_join_result(self, quiet, result):
        """In the loop function, branch back when a join reported a repeat."""
        repeat = self._builder.function.append_basic_block("effect_loop_repeat")
        done = self._builder.function.append_basic_block("effect_loop_join_done")
        self._builder.cbranch(
            self._builder.icmp_unsigned("==", self._builder.extract_value(result, 0), REPEATING), repeat, done
        )
        self._builder.position_at_end(repeat)
        tracking = self._save_managed_tracking()
        self._cps_repeat_iteration(quiet)
        self._restore_managed_tracking(tracking)
        self._builder.position_at_end(done)

    def _cps_repeat_iteration(self, quiet):
        self._release_tracked_since(quiet.snapshot, clear=True)
        self._builder.branch(quiet.head)
        for tracked in (self._list_locals, self._set_locals, self._map_locals, self._class_locals, self._option_locals):
            tracked.clear()
        self._closure_locals.clear()
