"""Run evaluated code: `python -m src.comptime.child` reads one job from stdin and writes the outcomes to stdout.

The compiler starts this process so that nothing that evaluated code does can stop the compiler. Each expression runs
in a fork of its own, with limits that the system enforces. A job is one line of JSON followed by LLVM IR, and the
answer is a JSON list with an object for each expression: its `value`, or its `failure` with the text that it wrote.
"""

from __future__ import annotations

import ctypes
import json
import mmap
import os
import resource
import select
import signal
import struct
import sys
from typing import Any

from llvmlite import binding  # type: ignore[import-untyped]

from src.comptime.instrument import STEPS_EXIT, TRACE_CALLS, TRACE_GLOBAL

# More than the largest value, in hexadecimal, with its JSON.
_MAX_ANSWER = 4 * 1024 * 1024
_MAX_TEXT = 4096
# What the instrumented code writes: the steps that are left, how many calls are open, a trap, and the first calls.
_TRACE_BYTES = 16 + 4 * TRACE_CALLS
_TOO_LARGE = 3


class _Reader:
    """Read a value of the runtime as data."""

    def __init__(self, runtime: ctypes.CDLL, limit: int) -> None:
        self.limit = limit
        self.taken = 0
        self.functions = {}
        for name, result in (
            ("sigil_string_bytes", ctypes.c_void_p),
            ("sigil_string_byte_length", ctypes.c_uint64),
            ("sigil_array_data", ctypes.c_void_p),
            ("sigil_array_len", ctypes.c_uint64),
        ):
            function = getattr(runtime, name)
            function.argtypes, function.restype = [ctypes.c_void_p], result
            self.functions[name] = function

    def bytes(self, address: int, size: int) -> bytes:
        self.taken += size
        if self.taken > self.limit:
            os._exit(_TOO_LARGE)
        return ctypes.string_at(address, size) if size else b""

    def read(self, address: int, shape: Any, sizes: dict[str, int]) -> Any:
        """Read the value stored at an address."""
        if isinstance(shape, str) and shape != "string":
            return self.bytes(address, sizes[shape]).hex()
        pointer = ctypes.c_void_p.from_address(address).value
        if shape == "string":
            size = self.functions["sigil_string_byte_length"](pointer)
            return self.bytes(self.functions["sigil_string_bytes"](pointer), size).decode()
        length, data = self.functions["sigil_array_len"](pointer), self.functions["sigil_array_data"](pointer)
        if isinstance(shape[0], str) and shape[0] != "string":
            return self.bytes(data, length * sizes[shape[0]]).hex()
        step = ctypes.sizeof(ctypes.c_void_p)
        self.bytes(data, length * step)  # Counts the elements before the loop over them.
        return [self.read(data + index * step, shape[0], sizes) for index in range(length)]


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
    signal.setitimer(signal.ITIMER_PROF, seconds)
    for function in functions:
        function()
    ctypes.CDLL(None).fflush(None)
    signal.setitimer(signal.ITIMER_PROF, 0)
    return reader.read(expression["address"], expression["shape"], job["sizes"])


def _drained(pipes: list[int], limits: list[int]) -> list[bytes]:
    """Read some pipes to their end, and keep the start of each."""
    found = {pipe: bytearray() for pipe in pipes}
    room = dict(zip(pipes, limits, strict=True))
    open_pipes = list(pipes)
    while open_pipes:
        for pipe in select.select(open_pipes, [], [])[0]:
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
    value, written = _drained([answer[0], text[0]], [_MAX_ANSWER, _MAX_TEXT])
    _, state, usage = os.wait4(child, 0)
    status = os.waitstatus_to_exitcode(state)
    seconds = usage.ru_utime + usage.ru_stime
    job["seconds"] -= seconds
    left, open_calls, reason = struct.unpack_from("qii", trace, 0)
    used = allowed - max(left, 0)
    job["total_steps"] -= used
    if status == 0:
        return {"value": json.loads(value), "steps": used, "seconds": seconds}
    calls = list(struct.unpack_from(f"{min(max(open_calls, 0), TRACE_CALLS)}i", trace, 16))
    failure = {
        _TOO_LARGE: "size",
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


def main() -> None:
    header, _, code = sys.stdin.buffer.read().partition(b"\n")
    job = json.loads(header)
    binding.load_library_permanently(job["runtime"])
    binding.initialize_native_target()
    binding.initialize_native_asmprinter()
    module = binding.parse_assembly(code.decode())
    known = {function.name for function in module.functions if function.is_declaration}
    known |= {value.name for value in module.global_variables if value.is_declaration}
    missing = sorted(name for name in known if not name.startswith("llvm.") and not binding.address_of_symbol(name))
    if missing:
        json.dump(
            [{"failure": "missing", "text": missing[0], "steps": 0, "seconds": 0.0} for _ in job["expressions"]],
            sys.stdout,
        )
        return
    machine = binding.Target.from_default_triple().create_target_machine()
    engine = binding.create_mcjit_compiler(module, machine)
    engine.finalize_object()
    trace = mmap.mmap(-1, _TRACE_BYTES)  # Shared, so it survives a fork that a trap ends.
    job["trace_memory"] = trace
    address = ctypes.addressof(ctypes.c_char.from_buffer(trace))
    ctypes.c_void_p.from_address(engine.get_global_value_address(TRACE_GLOBAL)).value = address
    reader = _Reader(ctypes.CDLL(job["runtime"]), job["size"])
    kind = ctypes.CFUNCTYPE(None)
    outcomes = []
    for expression in job["expressions"]:
        expression["address"] = engine.get_global_value_address(expression["name"])
        functions = [kind(engine.get_function_address(name)) for name in expression["functions"]]
        outcomes.append(_outcome(job, expression, functions, reader))
    json.dump(outcomes, sys.stdout)


if __name__ == "__main__":
    main()
