"""Lowering of std.concurrent.worker, and what a program with workers needs from every module.

A worker is a thread with a runtime of its own: the variables of the modules are thread-local, and each worker
initializes them before its entry and releases them at its end. A program that does not import std.concurrent.worker has
none of this code. The C side is in src/runtime/workers.
"""

from __future__ import annotations

import re
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.core_protocols import ERROR
from src.analyzer.symbols import FunctionSymbol, module_initializer_name
from src.analyzer.standard import WORKER_ERROR
from src.analyzer.types import (
    BOOL,
    BYTE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    STRING,
    ArrayType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    HandleType,
    MapType,
    MatrixType,
    OptionType,
    ReceiverType,
    RecordType,
    ResultType,
    SemanticType,
    SenderType,
    TaskType,
    TupleType,
    UnionType,
    WorkerType,
)
from src.codegen.record_cells import RecordCellType
from src.analyzer.workers import SEND, SPAWN
from src.codegen.union_typeops import union_inline_index

WORKER_START = "sigil.worker.start"
WORKER_END = "sigil.worker.end"
WORKER_TRAP = "sigil_worker_trap"

_POINTER = ir.IntType(8).as_pointer()
_NULL = ir.Constant(_POINTER, None)
_INT32 = ir.IntType(32)
_INT64 = ir.IntType(64)
# The structs of src/runtime/workers/transfer.h and workers.h.
_PART = ir.LiteralStructType((_INT64, _POINTER))
_SHAPE = ir.LiteralStructType((_INT32, _INT32, _POINTER, _POINTER, _POINTER))
_MESSAGE = ir.LiteralStructType((_POINTER, _POINTER, ir.IntType(8)))
_ENTRY = ir.LiteralStructType((*(_POINTER,) * 7, ir.IntType(8), ir.IntType(8)))
_REPLY = ir.LiteralStructType((_POINTER, _INT64, _INT64, _INT64))
_PLAIN = frozenset({NONE, BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64})
_CHANNEL_ENDS = (SenderType, ReceiverType)
_THUNK = ir.FunctionType(ir.VoidType(), (_POINTER, _POINTER, _POINTER))
_STRING, _COMPLEX, _LIST, _SET, _ARRAY, _MAP, _STRUCT, _OPTION, _RESULT, _UNION, _HANDLE, _ENUM, _MATRIX = range(13)


def _release_name(module_name: str) -> str:
    return f"{module_initializer_name(module_name)}.release"


class WorkerCodegenMixin:
    # Set for every module of a program that imports std.concurrent.worker.
    _worker_program: bool

    def _emit_worker_module(self: Any) -> None:
        """Emit the function that releases the variables of this module at the end of a worker."""
        release = self._runtime_function(_release_name(self._module_name), ir.VoidType())
        self._with_builder(release, self._release_module_variables)
        if not self._module_initializers:
            return
        for name, functions in (
            (WORKER_START, map(module_initializer_name, self._module_initializers)),
            (WORKER_END, map(_release_name, reversed(self._module_initializers))),
        ):
            builder = ir.IRBuilder(self._runtime_function(name, ir.VoidType()).append_basic_block("entry"))
            for function in functions:
                builder.call(self._runtime_function(function, ir.VoidType()), ())
            builder.ret_void()

    def _release_module_variables(self: Any, builder: ir.IRBuilder) -> None:
        for slot, kind in reversed(self._module_variables):
            self._release_task_value(builder.load(slot), kind)
        builder.ret_void()

    def _emit_worker_native(
        self: Any,
        symbol: FunctionSymbol,
        arguments: list[ir.Value],
        temporaries: list[tuple[ir.Value, SemanticType]],
        types: tuple[SemanticType, ...],
    ) -> ir.Value:
        """Call a native of std.concurrent.worker, which writes a Result that it returns through a last pointer."""
        native = symbol.native_intrinsic
        assert native is not None and symbol.signature is not None
        if native == SPAWN:
            return self._emit_worker_spawn(arguments, temporaries, types)
        bindings = dict(zip(symbol.type_parameters, types, strict=True))
        returned = self._substitute_type(symbol.signature.returns, bindings)
        if native == SEND:
            sender, value = arguments
            self._retain_managed(sender, SenderType(types[0]))
            value = self._crossing_value([value], types[:1], temporaries)
            arguments = [sender, value, self._worker_reply(NONE)]
        elif native == "sigil_worker_join":
            arguments = [*arguments, self._worker_reply(types[0])]
        elif native == "sigil_worker_recv":
            arguments = [*arguments, self._worker_reply(OptionType(types[0]))]
        elif native == "sigil_worker_channel":
            arguments = [*arguments, self._message_type(types[0])]
        result = self._call_worker_runtime(native, arguments, returned)
        if native != SEND:
            self._release_call_temporaries(temporaries)
        return result

    def _call_worker_runtime(self: Any, native: str, arguments: list[ir.Value], returned: SemanticType) -> ir.Value:
        result_type, slot = self._llvm_type(returned), None
        if isinstance(returned, ResultType):
            slot = self._entry_alloca(result_type, "worker_result")
            arguments = [*arguments, self._builder.bitcast(slot, _POINTER)]
            result_type = ir.VoidType()
        function = self._task_runtime(native, result_type, tuple(argument.type for argument in arguments))
        result = self._builder.call(function, arguments)
        return result if slot is None else self._builder.load(slot, name="worker_result")

    def _crossing_value(
        self: Any,
        values: list[ir.Value],
        kinds: tuple[SemanticType, ...],
        temporaries: list[tuple[ir.Value, SemanticType]],
    ) -> ir.Value:
        """Put values that go to another worker as one message in a slot, and return its address.

        The runtime takes the message, and copies it when anything else still refers to it. So the message gets
        references of its own, and the temporaries go before the call.
        """
        values = [self._retain_task_value(value, kind) for value, kind in zip(values, kinds, strict=True)]
        self._release_call_temporaries(temporaries)
        slot = self._entry_alloca(self._result_payload_llvm_type(_message_of(kinds)), "worker_value")
        for index, value in enumerate(values):
            self._builder.store(value, _place(self._builder, slot, index, len(values)))
        return self._builder.bitcast(slot, _POINTER)

    def _emit_worker_spawn(
        self: Any,
        arguments: list[ir.Value],
        temporaries: list[tuple[ir.Value, SemanticType]],
        types: tuple[SemanticType, ...],
    ) -> ir.Value:
        """Start a worker. The types are those of the parameters, what the entry returns, and what a join gives."""
        *parameters, returned, given = types
        function = self._builder.bitcast(self._builder.extract_value(arguments[0], 0), _POINTER)
        entry = self._worker_entry(tuple(parameters), returned, given)
        message = self._crossing_value(arguments[1:], tuple(parameters), temporaries)
        return self._call_worker_runtime(SPAWN, [entry, function, message], ResultType(WorkerType(given), WORKER_ERROR))

    def _worker_constant(self: Any, name: str, layout: ir.Type) -> tuple[ir.GlobalVariable, bool]:
        """Return the constant of a name, and whether it still needs a value."""
        known = self.module.globals.get(name)
        if isinstance(known, ir.GlobalVariable):
            return known, False
        constant = ir.GlobalVariable(self.module, layout, name=name)
        constant.linkage = "internal"
        constant.global_constant = True
        return constant, True

    def _worker_entry(
        self: Any, parameters: tuple[SemanticType, ...], returned: SemanticType, given: SemanticType
    ) -> ir.Constant:
        """Describe how a worker calls an entry of this signature, and what crosses back."""
        is_async = isinstance(returned, TaskType)
        result = returned.result if isinstance(returned, TaskType) else returned
        # The Result of the entry is that of the join.
        is_whole = result != given
        signature = f"{', '.join(map(str, parameters))} -> {returned}"
        name = f"{signature}{' whole' if is_whole else ''}"
        constant, is_new = self._worker_constant(f".sigil.worker.entry.{name}", _ENTRY)
        if is_new:
            crosses = ResultType(given, WORKER_ERROR) if is_whole else result
            pointers = (
                self._worker_thunk(name, FunctionType("callable", parameters, returned)).bitcast(_POINTER),
                self._runtime_function(WORKER_START, ir.VoidType()).bitcast(_POINTER),
                self._runtime_function(WORKER_END, ir.VoidType()).bitcast(_POINTER),
                self._message_type(_message_of(parameters)),
                self._type_ops_descriptor(result, allow_complex=True).bitcast(_POINTER),
                self._message_type(crosses),
                self._error_crossing(result).bitcast(_POINTER) if crosses != result else _NULL,
            )
            flags = (ir.Constant(ir.IntType(8), int(flag)) for flag in (is_async, is_whole))
            constant.initializer = ir.Constant(_ENTRY, [*pointers, *flags])
        return constant.bitcast(_POINTER)

    def _worker_thunk(self: Any, name: str, signature: FunctionType) -> ir.Function:
        """Emit the function that calls an entry with the message in one slot, and puts its result in another."""
        thunk = ir.Function(self.module, _THUNK, name=f".sigil.worker.call.{name}")
        thunk.linkage = "internal"
        builder = ir.IRBuilder(thunk.append_basic_block("entry"))
        function, message, result = thunk.args
        entry_type = self._callable_function_type(signature)
        count = len(signature.parameters)
        slot = builder.bitcast(message, self._result_payload_llvm_type(_message_of(signature.parameters)).as_pointer())
        values = [builder.load(_place(builder, slot, index, count)) for index in range(count)]
        value = builder.call(builder.bitcast(function, entry_type.as_pointer()), (_NULL, *values))
        if signature.returns != NONE:
            builder.store(value, builder.bitcast(result, value.type.as_pointer()))
        builder.ret_void()
        return thunk

    def _error_crossing(self: Any, result: ResultType) -> ir.Function:
        """Emit the function that turns a Result[T, Error] into a Result[T, WorkerError] in its place.

        An Error can be any object, so only its message crosses. Both errors are two pointers.
        """
        name = f".sigil.worker.error.{result}"
        known = self.module.globals.get(name)
        if isinstance(known, ir.Function):
            return known
        function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (_POINTER,)), name=name)
        function.linkage = "internal"

        def emit(builder: ir.IRBuilder) -> None:
            zero = ir.Constant(_INT32, 0)
            value = builder.bitcast(function.args[0], self._llvm_type(result).as_pointer())
            tag = builder.load(builder.gep(value, [zero, zero]))
            with builder.if_then(builder.icmp_unsigned("==", tag, ir.Constant(tag.type, 0))):
                place = builder.gep(value, [zero, ir.Constant(_INT32, 2)])
                error = builder.load(place)
                data, witness = builder.extract_value(error, 0), builder.extract_value(error, 1)
                slot = ir.Constant(_INT32, self._protocol_slots[ERROR.name]["message.read"])
                reader = ir.FunctionType(_POINTER, (_POINTER,)).as_pointer()
                read = builder.bitcast(builder.load(builder.gep(witness, [zero, slot])), reader)
                message = builder.call(read, (data,))
                self._retain_managed(message, STRING)
                self._release_managed(error, ERROR)
                failed = self._task_runtime("sigil_worker_failed", ir.VoidType(), (_POINTER, _POINTER))
                builder.call(failed, (builder.bitcast(place, _POINTER), message))
            builder.ret_void()

        self._with_builder(function, emit)
        return function

    def _worker_reply(self: Any, returned: SemanticType) -> ir.Constant:
        """Describe the Result that a Task of std.concurrent.worker completes with. That of `recv` holds an Option."""
        kind = ResultType(returned, WORKER_ERROR)
        constant, is_new = self._worker_constant(f".sigil.worker.reply.{returned}", _REPLY)
        if is_new:
            ops = self._type_ops_descriptor(kind, allow_complex=True).bitcast(_POINTER)
            layout = self._llvm_type(kind)
            value = _offset(layout, 1)
            item = value.add(_offset(self._llvm_type(returned), 1)) if isinstance(returned, OptionType) else value
            constant.initializer = ir.Constant(_REPLY, [ops, value, item, _offset(layout, 2)])
        return constant.bitcast(_POINTER)

    def _message_type(self: Any, kind: SemanticType) -> ir.Constant:
        constant, is_new = self._worker_constant(f".sigil.worker.message.{kind}", _MESSAGE)
        if is_new:
            ops = self._type_ops_descriptor(kind, allow_complex=True).bitcast(_POINTER)
            has_ends = ir.Constant(ir.IntType(8), int(self._has_channel_end(kind)))
            constant.initializer = ir.Constant(_MESSAGE, [ops, self._message_shape(kind), has_ends])
        return constant.bitcast(_POINTER)

    def _message_shape(self: Any, kind: SemanticType) -> ir.Constant:
        """Return what sigil_transfer needs to know about a type, or null when the value has no pointer in it."""
        number, parts = self._shape_parts_of(kind)
        if number is None or self._is_plain(kind):
            return _NULL
        constant, is_new = self._worker_constant(f".sigil.worker.shape.{kind}", _SHAPE)
        if not is_new:
            return constant.bitcast(_POINTER)
        # A union stores the two numbers of a complex, not a pointer to them.
        shapes = [
            (offset, _NULL if number == _UNION and part == COMPLEX else self._message_shape(part))
            for offset, part in parts
        ]
        table = _NULL
        if shapes:
            layout = ir.ArrayType(_PART, len(shapes))
            array, _ = self._worker_constant(f"{constant.name}.parts", layout)
            array.initializer = ir.Constant(layout, [ir.Constant(_PART, part) for part in shapes])
            table = array.bitcast(_POINTER)
        share = adopt = _NULL
        if isinstance(kind, HandleType) and number in {_HANDLE, _MATRIX}:
            share = self._task_runtime(f"{kind.runtime}_share", _POINTER, (_POINTER,)).bitcast(_POINTER)
        if isinstance(kind, _CHANNEL_ENDS):
            adopt = self._task_runtime("sigil_channel_end_adopt", ir.VoidType(), (_POINTER,)).bitcast(_POINTER)
        constant.initializer = ir.Constant(
            _SHAPE, [ir.Constant(_INT32, number), ir.Constant(_INT32, len(shapes)), table, share, adopt]
        )
        return constant.bitcast(_POINTER)

    def _has_channel_end(self: Any, kind: SemanticType, seen: frozenset[str] = frozenset()) -> bool:
        if isinstance(kind, _CHANNEL_ENDS):
            return True
        if kind.name in seen:  # An enum can contain itself.
            return False
        parts = self._shape_parts_of(kind)[1]
        return any(self._has_channel_end(part, seen | {kind.name}) for _, part in parts)

    def _is_plain(self: Any, kind: SemanticType) -> bool:
        number, parts = self._shape_parts_of(kind)
        if number in {_STRUCT, _OPTION, _RESULT, _UNION}:
            return all(self._is_plain(part) or number == _UNION and part == COMPLEX for _, part in parts)
        return number is None

    def _shape_parts_of(self: Any, kind: SemanticType) -> tuple[int | None, list[tuple[ir.Constant, SemanticType]]]:
        zero = ir.Constant(_INT64, 0)
        if kind in {STRING, COMPLEX}:
            return (_STRING if kind == STRING else _COMPLEX), []
        if isinstance(kind, EnumType):
            # A value without fields is a constant.
            possible = kind.variants()
            has_fields = any(kind.symbol.variants[name].fields for name in possible)
            # The place of a shape is the tag of its variant, so a variant that this type cannot have keeps its place.
            shapes = (kind.variant(name) if name in possible else NONE for name in kind.symbol.variants)
            return (_ENUM if has_fields else None), [(zero, shape) for shape in shapes]
        if isinstance(kind, RecordCellType):
            return _ENUM, [(zero, kind.content)]
        if isinstance(kind, HandleType):
            return (_MATRIX if isinstance(kind, MatrixType) else _HANDLE), []
        if isinstance(kind, MapType):
            return _MAP, [(zero, kind.key), (zero, kind.value)]
        if isinstance(kind, ArrayType):
            return _ARRAY, [(zero, kind.element)]
        if isinstance(kind, CollectionType):
            return (_SET if kind.name.startswith("set[") else _LIST), [(zero, kind.element)]
        if isinstance(kind, TupleType) and kind.variadic:
            return _LIST, [(zero, kind.elements[0])]
        if isinstance(kind, TupleType):
            return _STRUCT, self._parts_at(kind, list(enumerate(kind.elements)))
        if isinstance(kind, OptionType):
            return _OPTION, self._parts_at(kind, [(1, kind.inner)])
        if isinstance(kind, ResultType):
            return _RESULT, self._parts_at(kind, [(1, kind.success), (2, kind.error)])
        if isinstance(kind, UnionType):
            return _UNION, self._parts_at(kind, [(union_inline_index(kind, part) or 1, part) for part in kind.members])
        if isinstance(kind, RecordType) or isinstance(kind, GenericType) and isinstance(kind.base, RecordType):
            name = self._record_layout_name(kind)
            return _STRUCT, self._parts_at(kind, [(index, stored) for _, index, stored in self._stored_fields(name)])
        if kind not in _PLAIN:
            raise self._error(f"A value of type '{kind}' cannot go to another worker")
        return None, []

    def _parts_at(
        self: Any, kind: SemanticType, parts: list[tuple[int, SemanticType]]
    ) -> list[tuple[ir.Constant, SemanticType]]:
        layout = self._llvm_type(kind)
        return [(_offset(layout, index), part) for index, part in parts]


def _message_of(kinds: tuple[SemanticType, ...]) -> SemanticType:
    """The type of the one message that holds the arguments of an entry."""
    if len(kinds) > 1:
        return TupleType(kinds)
    return kinds[0] if kinds else NONE


def _place(builder: ir.IRBuilder, message: ir.Value, index: int, count: int) -> ir.Value:
    """Return the address of one argument in a message: a single argument is the message."""
    return message if count == 1 else builder.gep(message, [ir.Constant(_INT32, 0), ir.Constant(_INT32, index)])


def _offset(layout: ir.Type, index: int) -> ir.Constant:
    start = ir.Constant(layout.as_pointer(), None)
    return start.gep([ir.Constant(_INT32, 0), ir.Constant(_INT32, index)]).ptrtoint(_INT64)


_GLOBAL = re.compile(r'^@("?)([^"\n]+?)\1 = ((?:(?!global |constant )\S+ )*)(?=global )', re.MULTILINE)

# The calls and the declaration, but not a string of the program with this text.
_TRAP = re.compile(r"^(declare void |  (?:tail |notail |musttail )?call void )@llvm\.trap\(\)", re.MULTILINE)


def isolate_workers(llvm_ir: str, variables: frozenset[str], *, library: bool) -> str:
    """Give each worker its own variables, and let a trap end only the worker.

    llvmlite has no way to write a thread-local variable.
    """
    storage = "thread_local" if library else "thread_local(localexec)"

    def replace(match: re.Match[str]) -> str:
        return f"{match[0]}{storage} " if match[2] in variables else match[0]

    return _TRAP.sub(rf"\1@{WORKER_TRAP}()", _GLOBAL.sub(replace, llvm_ir))


__all__ = ["WorkerCodegenMixin", "isolate_workers"]
