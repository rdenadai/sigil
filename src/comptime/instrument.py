"""Make evaluated LLVM IR count its steps, and note its open calls and the reason of a trap.

It works on the text of the linked module, so the code generator needs no second mode. A step is the start of a
function or the next turn of a loop: a count, unlike a time, is the same on each machine.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

TRACE_GLOBAL = "sigil.comptime.trace"
TRACE_CALLS = 1024
OUT_OF_MEMORY = "out of memory"
# With the shape of a struct, the name of the numbers that describe it: its size, and the place of each part.
LAYOUT = "sigil.comptime.layout."
# How many values can be inside each other. An enum can hold itself, and the compiler reads a literal recursively.
MAX_DEPTH = 64
STEPS_EXIT = 5  # The exit status when no step is left.
_FUNCTION = re.compile(r'^define [^@]*@("[^"]+"|[^\s(]+)\(')
_LABEL = re.compile(r'^("[^"]+"|[-\w.$]+):')
_BRANCH = re.compile(r'label %("[^"]+"|[-\w.$]+)')

# The memory that the global points to: the steps left, the depth of the calls, a trap, and the first calls.
_HELPERS = f"""
@{TRACE_GLOBAL} = global i8* null

declare void @_exit(i32)

define internal void @sigil.comptime.step() {{
entry:
  %memory = load i8*, i8** @{TRACE_GLOBAL}, align 8
  %steps = bitcast i8* %memory to i64*
  %before = load i64, i64* %steps, align 8
  %after = sub i64 %before, 1
  store i64 %after, i64* %steps, align 8
  %done = icmp sle i64 %before, 0
  br i1 %done, label %stop, label %go
stop:
  call void @_exit(i32 {STEPS_EXIT})
  unreachable
go:
  ret void
}}

define internal void @sigil.comptime.enter(i32 %name) {{
entry:
  %memory = load i8*, i8** @{TRACE_GLOBAL}, align 8
  %words = bitcast i8* %memory to i32*
  %place = getelementptr i32, i32* %words, i64 2
  %depth = load i32, i32* %place, align 4
  %deeper = add i32 %depth, 1
  store i32 %deeper, i32* %place, align 4
  %fits = icmp slt i32 %depth, {TRACE_CALLS}
  br i1 %fits, label %note, label %done
note:
  %index = add i32 %depth, 4
  %call = getelementptr i32, i32* %words, i32 %index
  store i32 %name, i32* %call, align 4
  br label %done
done:
  ret void
}}

define internal void @sigil.comptime.leave() {{
entry:
  %memory = load i8*, i8** @{TRACE_GLOBAL}, align 8
  %words = bitcast i8* %memory to i32*
  %place = getelementptr i32, i32* %words, i64 2
  %depth = load i32, i32* %place, align 4
  %less = sub i32 %depth, 1
  store i32 %less, i32* %place, align 4
  ret void
}}

define internal void @sigil.comptime.trap(i32 %reason) {{
entry:
  %memory = load i8*, i8** @{TRACE_GLOBAL}, align 8
  %words = bitcast i8* %memory to i32*
  %place = getelementptr i32, i32* %words, i64 3
  store i32 %reason, i32* %place, align 4
  ret void
}}
"""


def _reason(label: str) -> str:
    """Read the reason of a trap from the name of its block, as `trap_integer_overflow.2`."""
    name = re.sub(r"[.\d]*$", "", label)
    return name.removeprefix("trap_").replace("_", " ")


def instrument(ir_text: str, functions: Mapping[str, str]) -> tuple[str, list[str]]:
    """Return the instrumented module, and the texts that its numbers stand for.

    `functions` maps the name of a function in the module to its name in the program; only these show as calls.
    """
    texts: list[str] = [""]
    numbers: dict[str, int] = {}

    def number(text: str) -> int:
        if text not in numbers:
            numbers[text] = len(texts)
            texts.append(text)
        return numbers[text]

    lines: list[str] = []
    seen: set[str] = set()
    label = ""
    inside = shown = starting = False
    for line in ir_text.splitlines():
        if not inside:
            if (match := _FUNCTION.match(line)) is not None:
                name = match[1].strip('"')
                inside, starting = True, True
                shown = name in functions
                title = functions.get(name, "")
                seen.clear()
            lines.append(line)
            continue
        if line == "}":
            inside = False
        elif (match := _LABEL.match(line)) is not None:
            label = match[1].strip('"')
            if not label.startswith("trap_"):  # The checks of a function share it, so a later one jumps back.
                seen.add(label)
            lines.append(line)
            if starting:
                starting = False
                lines.append("  call void @sigil.comptime.step()")
                if shown:
                    lines.append(f"  call void @sigil.comptime.enter(i32 {number(title)})")
            continue
        elif line.startswith("  br ") and any(name.strip('"') in seen for name in _BRANCH.findall(line)):
            lines.append("  call void @sigil.comptime.step()")
        elif shown and line.startswith("  ret "):
            lines.append("  call void @sigil.comptime.leave()")
        elif line.startswith("  call void @sigil_trap_report("):
            continue  # The compiler reports the reason, and the position of the expression.
        elif line.startswith("  call void @llvm.trap()"):
            lines.append(f"  call void @sigil.comptime.trap(i32 {number(_reason(label))})")
        lines.append(line)
    return "\n".join([*lines, _HELPERS]), texts
