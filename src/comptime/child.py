"""Run evaluated code in a fork of the compiler, which has the modules that this needs, so nothing loads them again.

The compiler starts this process so that nothing that evaluated code does can stop the compiler. Each expression runs
in a fork of its own, with limits that the system enforces. The answer is a JSON list with an object for each
expression: its `value`, or its `failure` with the text that it wrote.
"""

from __future__ import annotations

import ctypes
import faulthandler
import gc
import json
import mmap
import os
import resource
import select
import signal
import struct
import sys
import time
import traceback
from collections.abc import Callable
from functools import cache
from typing import Any, NoReturn

from llvmlite import binding  # type: ignore[import-untyped]

from src.comptime.instrument import LAYOUT, MAX_DEPTH, STEPS_EXIT, TRACE_CALLS, TRACE_GLOBAL

# More than the largest value with its JSON, which can write a byte with many characters.
_MAX_ANSWER = 64 * 1024 * 1024
_MAX_TEXT = 4096
# What the instrumented code writes: the steps that are left, how many calls are open, a trap, and the first calls.
_TIMES = 16 + 4 * TRACE_CALLS
# Behind them, two float64 of `_run`: the processor time when the evaluated code began, and when it ended.
_TRACE_BYTES = _TIMES + 16
_TOO_LARGE = 3
_TOO_DEEP = 4
_POINTER = ctypes.sizeof(ctypes.c_void_p)
# The cell of an enum value: a count and a table come before the number of the variant, and the fields after it.
_ENUM_TAG = 16
_ENUM_FIELDS = 24
_STRUCTS = {"tuple", "option", "record"}
_SEQUENCES = {"list": "list", "values": "list", "set": "set"}


class _Reader:
    """Read a value of the runtime as data."""

    def __init__(self, runtime: ctypes.CDLL, limit: int, sizes: dict[str, int], layout_of: Callable[[str], int]):
        self.runtime = runtime
        self.left = limit
        self.sizes = sizes
        self.layout_of = layout_of
        self.fields: dict[str, list] = {}

    def call(self, name: str, *arguments: Any, result: Any = ctypes.c_uint64) -> Any:
        function = getattr(self.runtime, name)
        function.restype = result
        return function(*arguments)

    def count(self, size: int) -> None:
        self.left -= size
        if self.left < 0:
            os._exit(_TOO_LARGE)

    def layout(self, key: str, index: int) -> int:
        """The size of a struct, or the place of part `index` - 1 in it."""
        return ctypes.c_uint64.from_address(self.layout_of(key) + 8 * index).value

    def size(self, shape: Any) -> int:
        if isinstance(shape, str):
            return self.sizes.get(shape, _POINTER)
        return self.layout(json.dumps(shape), 0) if shape[0] in _STRUCTS else _POINTER

    def read(self, address: int, shape: Any, depth: int = 0) -> Any:
        """Read the value stored at an address. Whoever has the storage counts its size."""
        if isinstance(shape, str) and shape != "string":
            return ctypes.string_at(address, self.sizes[shape]).hex()
        if depth > MAX_DEPTH:
            os._exit(_TOO_DEEP)
        depth += 1
        if shape[0] in _STRUCTS:
            return self.struct(address, shape, depth)
        pointer = ctypes.c_void_p.from_address(address)
        if shape == "string":
            size = self.call("sigil_string_byte_length", pointer)
            self.count(size)
            data = self.call("sigil_string_bytes", pointer, result=ctypes.c_void_p)
            return ctypes.string_at(data, size).decode() if size else ""
        what, *parts = shape
        if what == "enum":
            return self.variant(pointer.value or 0, shape, depth)
        if what == "map":
            columns = (self.call(f"sigil_map_{part}", pointer, result=ctypes.c_void_p) for part in ("keys", "values"))
            return [self.items("list", ctypes.c_void_p(column), part, depth) for column, part in zip(columns, parts)]
        return self.items(what, pointer, parts[0], depth)

    def struct(self, address: int, shape: list, depth: int) -> Any:
        key = json.dumps(shape)
        parts = [part for _, part in self.fields[key]] if shape[0] == "record" else shape[1:]
        if shape[0] == "option":
            # The mark that there is a value comes first.
            return (
                [self.read(address + self.layout(key, 2), parts[0], depth)] if ctypes.string_at(address, 1)[0] else None
            )
        return self.parts(address, key, parts, depth)

    def parts(self, address: int, key: str, parts: list, depth: int) -> list:
        return [self.read(address + self.layout(key, index), part, depth) for index, part in enumerate(parts, start=1)]

    def variant(self, cell: int, shape: list, depth: int) -> list:
        tag = ctypes.c_uint64.from_address(cell + _ENUM_TAG).value
        parts = [part for _, part in self.fields[json.dumps(shape)][tag][1]]
        if not parts:
            return [tag]
        key = f"{json.dumps(shape)}.{tag}"
        self.count(_ENUM_FIELDS + self.layout(key, 0))
        return [tag, *self.parts(cell + _ENUM_FIELDS, key, parts, depth)]

    def items(self, what: str, pointer: ctypes.c_void_p, element: Any, depth: int) -> Any:
        """The elements of a collection; scalars stay together."""
        size = self.size(element)
        length = self.call(f"sigil_{_SEQUENCES.get(what, what)}_len", pointer)
        self.count(length * max(size, 1))
        if what == "array":
            data = self.call("sigil_array_data", pointer, result=ctypes.c_void_p) or 0
        else:
            buffer = ctypes.create_string_buffer(length * size)
            data = ctypes.addressof(buffer)
            get = getattr(self.runtime, f"sigil_{_SEQUENCES[what]}_get")
            get.restype = ctypes.c_uint8
            get.argtypes = [ctypes.c_void_p, ctypes.c_uint64, ctypes.c_void_p]
            for index in range(length):
                get(pointer, index, data + index * size)
        if isinstance(element, str) and element != "string":
            return ctypes.string_at(data, length * size).hex() if length else ""
        return [self.read(data + index * size, element, depth) for index in range(length)]


def _limit(kind: int, value: int) -> None:
    """Lower a limit; one that is lower already stays."""
    _, hard = resource.getrlimit(kind)
    if hard == resource.RLIM_INFINITY or value < hard:
        resource.setrlimit(kind, (value, hard))


def _run(job: dict[str, Any], expression: dict[str, Any], functions: list[Any], reader: _Reader, seconds: float) -> Any:
    """Evaluate one expression in this process, which ends right after."""
    _limit(resource.RLIMIT_CORE, 0)
    _limit(resource.RLIMIT_STACK, job["stack"])
    if sys.platform.startswith("linux"):  # The other systems do not count, or do not enforce, the address space.
        with open("/proc/self/statm") as file:
            _limit(resource.RLIMIT_AS, int(file.read().split()[0]) * resource.getpagesize() + job["memory"])
    # Processor time, so that the other programs of the machine do not decide what a build accepts.
    signal.signal(signal.SIGPROF, signal.SIG_DFL)
    struct.pack_into("d", job["trace_memory"], _TIMES, time.process_time())
    signal.setitimer(signal.ITIMER_PROF, seconds)
    for function in functions:
        function()
    ctypes.CDLL(None).fflush(None)
    signal.setitimer(signal.ITIMER_PROF, 0)
    struct.pack_into("d", job["trace_memory"], _TIMES + 8, time.process_time())
    reader.fields = expression["fields"]
    return reader.read(expression["address"], expression["shape"])


def drained(pipes: list[int], limits: list[int], seconds: float | None = None) -> list[bytes]:
    """Read some pipes to their end, and keep the start of each. TimeoutError when that takes longer than `seconds`."""
    end = None if seconds is None else time.monotonic() + seconds
    found = {pipe: bytearray() for pipe in pipes}
    room = dict(zip(pipes, limits, strict=True))
    open_pipes = list(pipes)
    while open_pipes:
        ready = select.select(open_pipes, [], [], None if end is None else max(end - time.monotonic(), 0))[0]
        if not ready:
            for pipe in open_pipes:
                os.close(pipe)
            raise TimeoutError
        for pipe in ready:
            data = os.read(pipe, 65536)
            if not data:
                open_pipes.remove(pipe)
                os.close(pipe)
            found[pipe] += data[: room[pipe] - len(found[pipe])]
    return [bytes(found[pipe]) for pipe in pipes]


def _outcome(job: dict[str, Any], expression: dict[str, Any], functions: list[Any], reader: _Reader) -> Any:
    if job["seconds"] <= 0:
        return {"failure": "budget", "steps": 0, "seconds": 0.0}
    trace = job["trace_memory"]
    allowed = min(job["steps"], job["total_steps"])
    struct.pack_into("qii", trace, 0, allowed, 0, 0)
    struct.pack_into("dd", trace, _TIMES, 0.0, 0.0)
    answer, text = os.pipe(), os.pipe()
    child = os.fork()
    if child == 0:
        try:
            os.dup2(text[1], 1)
            os.dup2(text[1], 2)
            for pipe in (answer[0], text[0], text[1]):
                os.close(pipe)
            data = json.dumps(_run(job, expression, functions, reader, job["seconds"])).encode()
            with os.fdopen(answer[1], "wb") as file:
                file.write(data)
            os._exit(0)
        except BaseException as error:
            os.write(2, repr(error).encode())
            os._exit(1)
    os.close(answer[1])
    os.close(text[1])
    value, written = drained([answer[0], text[0]], [_MAX_ANSWER, _MAX_TEXT])
    _, state, usage = os.wait4(child, 0)
    status = os.waitstatus_to_exitcode(state)
    # The start and the end of the fork take longer in a larger compiler, and are not the time of the code.
    began, ended = struct.unpack_from("dd", trace, _TIMES)
    seconds = max((ended or usage.ru_utime + usage.ru_stime) - began, 0.0)
    job["seconds"] -= seconds
    left, open_calls, reason = struct.unpack_from("qii", trace, 0)
    used = allowed - max(left, 0)
    job["total_steps"] -= used
    if status == 0:
        return {"value": json.loads(value), "steps": used, "seconds": seconds}
    calls = list(struct.unpack_from(f"{min(max(open_calls, 0), TRACE_CALLS)}i", trace, 16))
    failure = {
        _TOO_LARGE: "size",
        _TOO_DEEP: "depth",
        STEPS_EXIT: "steps",
        -signal.SIGPROF: "time",
        -signal.SIGSEGV: "stack",
        -signal.SIGBUS: "stack",
        -signal.SIGILL: "trap",
        -signal.SIGTRAP: "trap",
    }.get(status, "stopped")
    return {
        "failure": failure,
        "text": written.decode(errors="replace").strip(),
        "calls": calls,
        "depth": open_calls,
        "reason": reason,
        "steps": used,
        "seconds": seconds,
    }


def serve(job: dict[str, Any], code: str, answer: int, problem: int) -> NoReturn:
    """Do a job in this process, a new fork, and end it. `answer` and `problem` are pipes to the compiler."""
    try:
        os.setsid()
        faulthandler.disable()  # The compiler explains a signal itself.
        gc.disable()  # It would copy the memory that this process shares with the compiler.
        for output in (1, 2):
            os.dup2(problem, output)
        outcomes = json.dumps(_outcomes(job, code)).encode()
        with os.fdopen(answer, "wb") as file:
            file.write(outcomes)
        os._exit(0)
    except BaseException:
        os.write(2, traceback.format_exc().encode())
        os._exit(1)


def _outcomes(job: dict[str, Any], code: str) -> list[Any]:
    binding.load_library_permanently(job["runtime"])
    binding.initialize_native_target()
    binding.initialize_native_asmprinter()
    module = binding.parse_assembly(code)
    known = {function.name for function in module.functions if function.is_declaration}
    known |= {value.name for value in module.global_variables if value.is_declaration}
    missing = sorted(name for name in known if not name.startswith("llvm.") and not binding.address_of_symbol(name))
    if missing:
        return [{"failure": "missing", "text": missing[0], "steps": 0, "seconds": 0.0} for _ in job["expressions"]]
    machine = binding.Target.from_default_triple().create_target_machine(opt=0 if job["quick_code"] else 2)
    engine = binding.create_mcjit_compiler(module, machine)
    engine.finalize_object()
    trace = mmap.mmap(-1, _TRACE_BYTES)  # Shared, so it survives a fork that a trap ends.
    job["trace_memory"] = trace
    address = ctypes.addressof(ctypes.c_char.from_buffer(trace))
    ctypes.c_void_p.from_address(engine.get_global_value_address(TRACE_GLOBAL)).value = address
    reader = _Reader(
        ctypes.CDLL(job["runtime"]),
        job["size"],
        job["sizes"],
        cache(lambda key: engine.get_global_value_address(LAYOUT + key)),
    )
    kind = ctypes.CFUNCTYPE(None)
    outcomes = []
    for expression in job["expressions"]:
        expression["address"] = engine.get_global_value_address(expression["name"])
        functions = [kind(engine.get_function_address(name)) for name in expression["functions"]]
        outcomes.append(_outcome(job, expression, functions, reader))
    return outcomes


__all__ = ["drained", "serve"]
