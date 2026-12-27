"""Time the solver inside one compiler process. Only the untimed timeout control substitutes an answer."""

import json
import sys
import time
from pathlib import Path
from resource import RUSAGE_CHILDREN, getrusage
from typing import Any


def main() -> int:
    log, mode, *args = sys.argv[1:]
    sys.path.insert(0, str(Path.cwd()))
    from src import main as compiler

    selected: list[str] = []
    report: dict[str, Any] = {"selected": selected, "queries": 0, "solver_wall_s": 0.0, "solver_cpu_s": 0.0}
    if "--verify=remove" in args:
        from src.verification import report as verification
        from src.verification.program import Program
        from src.verification.solver import Answer

        original_subjects = Program.subjects
        original_ask = verification.ask

        def subjects(program: Program):
            for module, subject in original_subjects(program):
                selected.append(subject.name)
                yield module, subject

        def ask(*arguments: Any) -> Answer:
            report["queries"] += 1
            if mode == "timeout":
                return Answer("unknown", timed_out=True)
            before = getrusage(RUSAGE_CHILDREN)
            start = time.perf_counter()
            answer = original_ask(*arguments)
            report["solver_wall_s"] += time.perf_counter() - start
            after = getrusage(RUSAGE_CHILDREN)
            report["solver_cpu_s"] += (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)
            return answer

        Program.subjects = subjects
        verification.ask = ask

    status = compiler.main(args)
    Path(log).write_text(json.dumps(report))
    return status


if __name__ == "__main__":
    sys.exit(main())
