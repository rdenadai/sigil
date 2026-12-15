"""Iterative traversal for generated effect frame callbacks."""

from llvmlite import ir

CLONE = "clone"
RELEASE = "release"

_ITEMS = ".sigil.cps.work.items"
_COUNT = ".sigil.cps.work.count"
_CAPACITY = ".sigil.cps.work.capacity"
_DEPTH = ".sigil.cps.work.depth"


class FrameWorklistCodegenMixin:
    """Drain generated frame clones and releases without native recursion."""

    def _cps_work_pointer(self):
        return ir.IntType(8).as_pointer()

    def _cps_work_thunk_type(self):
        pointer = self._cps_work_pointer()
        return ir.FunctionType(ir.VoidType(), (pointer, pointer)).as_pointer()

    def _cps_work_item_type(self):
        pointer = self._cps_work_pointer()
        return ir.LiteralStructType((pointer, pointer, self._cps_work_thunk_type()))

    def _cps_work_runtime(self, name, function_type):
        return self.module.globals.get(name) or ir.Function(self.module, function_type, name=name)

    def _cps_work_state(self):
        pointer = self._cps_work_pointer()
        counter = ir.IntType(64)
        depth_type = ir.IntType(32)
        state = {}
        for name, value_type, initial in (
            (_ITEMS, pointer, ir.Constant(pointer, None)),
            (_COUNT, counter, ir.Constant(counter, 0)),
            (_CAPACITY, counter, ir.Constant(counter, 0)),
            (_DEPTH, depth_type, ir.Constant(depth_type, 0)),
        ):
            variable = self.module.globals.get(name)
            if variable is None:
                variable = ir.GlobalVariable(self.module, value_type, name)
                variable.linkage = "internal"
                variable.storage_class = "thread_local"
                variable.initializer = initial
            state[name] = variable
        return state

    def _cps_work_thunk(self, action):
        pointer = self._cps_work_pointer()
        name = f".sigil.cps.work.{action}"
        existing = self.module.globals.get(name)
        if existing is not None:
            return existing
        function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (pointer, pointer)), name=name)
        function.linkage = "private"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        if action == CLONE:
            clone = self._cps_work_runtime("sigil_effect_frame_clone", ir.FunctionType(pointer, (pointer,)))
            target = builder.bitcast(function.args[1], pointer.as_pointer())
            builder.store(builder.call(clone, (function.args[0],)), target)
        else:
            release = self._cps_work_runtime("sigil_effect_frame_release", ir.FunctionType(ir.VoidType(), (pointer,)))
            builder.call(release, (function.args[0],))
        builder.ret_void()
        return function

    def _cps_work_push(self):
        pointer = self._cps_work_pointer()
        counter = ir.IntType(64)
        name = ".sigil.cps.work.push"
        existing = self.module.globals.get(name)
        if existing is not None:
            return existing
        item_type = self._cps_work_item_type()
        thunk_type = self._cps_work_thunk_type()
        function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (pointer, pointer, thunk_type)), name=name)
        function.linkage = "private"
        state = self._cps_work_state()
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        count = builder.load(state[_COUNT])
        capacity = builder.load(state[_CAPACITY])
        grow = function.append_basic_block("grow")
        store = function.append_basic_block("store")
        builder.cbranch(builder.icmp_unsigned(">=", count, capacity), grow, store)
        builder.position_at_end(grow)
        empty = builder.icmp_unsigned("==", capacity, ir.Constant(counter, 0))
        doubled = builder.mul(capacity, ir.Constant(counter, 2))
        grown_capacity = builder.select(empty, ir.Constant(counter, 16), doubled)
        element = builder.ptrtoint(
            builder.gep(ir.Constant(item_type.as_pointer(), None), (ir.Constant(ir.IntType(32), 1),)), counter
        )
        realloc = self._cps_work_runtime("realloc", ir.FunctionType(pointer, (pointer, counter)))
        grown = builder.call(realloc, (builder.load(state[_ITEMS]), builder.mul(grown_capacity, element)))
        failed = function.append_basic_block("failed")
        grown_block = function.append_basic_block("grown")
        builder.cbranch(builder.icmp_unsigned("==", grown, ir.Constant(pointer, None)), failed, grown_block)
        builder.position_at_end(failed)
        builder.call(self._cps_work_runtime("llvm.trap", ir.FunctionType(ir.VoidType(), ())), ())
        builder.unreachable()
        builder.position_at_end(grown_block)
        builder.store(grown, state[_ITEMS])
        builder.store(grown_capacity, state[_CAPACITY])
        builder.branch(store)
        builder.position_at_end(store)
        index = builder.load(state[_COUNT])
        items = builder.bitcast(builder.load(state[_ITEMS]), item_type.as_pointer())
        entry = builder.gep(items, (index,))
        for position, argument in enumerate(function.args):
            builder.store(
                argument, builder.gep(entry, (ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), position)))
            )
        builder.store(builder.add(index, ir.Constant(counter, 1)), state[_COUNT])
        builder.ret_void()
        return function

    def _cps_work_drain(self):
        pointer = self._cps_work_pointer()
        counter = ir.IntType(64)
        name = ".sigil.cps.work.drain"
        existing = self.module.globals.get(name)
        if existing is not None:
            return existing
        item_type = self._cps_work_item_type()
        function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), ()), name=name)
        function.linkage = "private"
        state = self._cps_work_state()
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        loop = function.append_basic_block("loop")
        pop = function.append_basic_block("pop")
        finish = function.append_basic_block("finish")
        release_items = function.append_basic_block("release")
        done = function.append_basic_block("done")
        builder.branch(loop)
        builder.position_at_end(loop)
        count = builder.load(state[_COUNT])
        builder.cbranch(builder.icmp_unsigned("==", count, ir.Constant(counter, 0)), finish, pop)
        builder.position_at_end(pop)
        index = builder.sub(count, ir.Constant(counter, 1))
        builder.store(index, state[_COUNT])
        items = builder.bitcast(builder.load(state[_ITEMS]), item_type.as_pointer())
        entry = builder.gep(items, (index,))
        zero = ir.Constant(ir.IntType(32), 0)
        arguments = tuple(
            builder.load(builder.gep(entry, (zero, ir.Constant(ir.IntType(32), position)))) for position in range(3)
        )
        builder.call(arguments[2], (arguments[0], arguments[1]))
        builder.branch(loop)
        builder.position_at_end(finish)
        remaining = builder.load(state[_ITEMS])
        builder.cbranch(builder.icmp_unsigned("==", remaining, ir.Constant(pointer, None)), done, release_items)
        builder.position_at_end(release_items)
        free = self._cps_work_runtime("free", ir.FunctionType(ir.VoidType(), (pointer,)))
        builder.call(free, (remaining,))
        builder.store(ir.Constant(pointer, None), state[_ITEMS])
        builder.store(ir.Constant(counter, 0), state[_CAPACITY])
        builder.branch(done)
        builder.position_at_end(done)
        builder.ret_void()
        return function

    def _emit_cps_frame_actions(self, actions, emit_immediate=None):
        """Emit frame actions in declaration order without native recursion.

        ``actions`` holds ``(value, slot, action)`` triples in the order the
        callback would run them; ``slot`` is ``None`` for releases. Nested
        callbacks push onto the shared worklist and the outermost callback
        drains it, so depth never grows with the frame chain.
        """
        pointer = self._cps_work_pointer()
        thunk_type = self._cps_work_thunk_type()
        depth_type = ir.IntType(32)
        state = self._cps_work_state()
        push = self._cps_work_push()
        drain = self._cps_work_drain()
        builder = self._builder
        depth = builder.load(state[_DEPTH])
        builder.store(builder.add(depth, ir.Constant(depth_type, 1)), state[_DEPTH])
        for value, slot, action in reversed(tuple(actions)):
            thunk = builder.bitcast(self._cps_work_thunk(action), thunk_type)
            value_pointer = value if value.type == pointer else builder.bitcast(value, pointer)
            if slot is None:
                slot_pointer = ir.Constant(pointer, None)
            else:
                slot_pointer = slot if slot.type == pointer else builder.bitcast(slot, pointer)
            builder.call(push, (value_pointer, slot_pointer, thunk))
        if emit_immediate is not None:
            emit_immediate()
        outer = builder.icmp_unsigned("==", depth, ir.Constant(depth_type, 0))
        drain_block = builder.function.append_basic_block("cps_work_drain")
        exit_block = builder.function.append_basic_block("cps_work_exit")
        builder.cbranch(outer, drain_block, exit_block)
        builder.position_at_end(drain_block)
        builder.call(drain, ())
        builder.branch(exit_block)
        builder.position_at_end(exit_block)
        builder.store(depth, state[_DEPTH])
