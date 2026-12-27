"""One build with a clock around the functions of each phase. `run.py --phases` starts this file for every build.

    python tests/benchmarks/phases.py REPORT START COMPILER_ARGUMENT...

It runs the compiler of the current folder, which has no instrumentation itself. The clock of a phase stops while
another phase inside it runs. All that analysis starts to compute a `comptime` value, tools and link too, is analysis.
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from resource import RUSAGE_CHILDREN, RUSAGE_SELF, getrusage
from typing import Any

# "start" ends when the compiler is imported. "cache" is the cache of objects in the build folder. "other" has the text
# of tokens and AST, and the files of the build. The runner adds the end of the process, which no clock inside sees.
PHASES = ("start", "parse", "analysis", "IR", "opt", "llc", "runtime", "link", "cache", "other")


class Clock:
    """The CPU and wall seconds of each phase, with those of the tools that ran in it."""

    def __init__(self, started: float) -> None:
        self.phases = {phase: {"cpu_s": 0.0, "wall_s": 0.0} for phase in PHASES}
        self.tools: Counter[str] = Counter()
        self._running = ["start"]
        self._last = {"cpu_s": 0.0, "wall_s": started}

    def switch(self) -> None:
        """Give the time since the last switch to the phase that runs."""
        usages = getrusage(RUSAGE_SELF), getrusage(RUSAGE_CHILDREN)
        now = {"cpu_s": sum(usage.ru_utime + usage.ru_stime for usage in usages), "wall_s": time.monotonic()}
        for key, value in now.items():
            self.phases[self._running[-1]][key] += value - self._last[key]
        self._last = now

    @contextmanager
    def phase(self, name: str) -> Iterator[None]:
        self.switch()
        self._running.append("analysis" if "analysis" in self._running else name)
        try:
            yield
        finally:
            self.switch()
            self._running.pop()

    def watch(self, owner: Any, name: str, phase: str) -> None:
        function = getattr(owner, name)

        def timed(*arguments: Any, **options: Any) -> Any:
            with self.phase(phase):
                return function(*arguments, **options)

        setattr(owner, name, timed)

    def watch_tools(self, run_command: Callable[..., Any]) -> Callable[..., Any]:
        """Count the tools, and time the two of LLVM. Threads run the others, inside the phase that waits for them."""

        def timed(command: list[str], *arguments: Any, **options: Any) -> Any:
            tool = Path(command[0]).name
            self.tools["C compile" if "-c" in command and "-E" not in command else tool] += 1
            if tool not in PHASES:
                return run_command(command, *arguments, **options)
            with self.phase(tool):
                return run_command(command, *arguments, **options)

        return timed


def main() -> int:
    report, started, *arguments = sys.argv[1:]
    clock = Clock(float(started))
    sys.path.insert(0, str(Path.cwd()))
    from src import main as compiler
    from src import runtime_build

    clock.watch(compiler.Lexer, "tokenize", "parse")
    clock.watch(compiler.Parser, "parse", "parse")
    clock.watch(compiler, "load_module_graph", "parse")
    clock.watch(compiler, "analyze_module_graph", "analysis")
    clock.watch(compiler, "compile_module_graph", "IR")
    clock.watch(compiler, "link_program", "link")
    clock.watch(runtime_build, "cached_runtime_inputs", "runtime")
    clock.watch(compiler, "cache_key", "cache")
    clock.watch(compiler.BuildCache, "load", "cache")
    clock.watch(compiler.BuildCache, "save", "cache")
    compiler.run_command = clock.watch_tools(compiler.run_command)
    sys.argv[1:] = arguments
    with clock.phase("other"):
        status = compiler.main()
    Path(report).write_text(json.dumps({"phases": clock.phases, "tools": clock.tools}))
    return status


if __name__ == "__main__":
    sys.exit(main())
