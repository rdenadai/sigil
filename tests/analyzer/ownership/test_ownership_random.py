"""No accepted program leaves a `linear` variable open or ends it twice. docs/examples/04-expert/23-linear-types.sl."""

from random import Random

from tests.analyzer.ownership.programs import DECLARATIONS, errors
from tests.analyzer.ownership.random_programs import SIGNATURE, Generator, problem, small_programs, source


def test_random_programs_agree_with_a_model_that_runs_every_path() -> None:
    accepted = rejected = 0
    for seed in range(300):
        program = Generator(Random(seed)).program()
        body = source(program)
        lines = "".join(f"    {line}\n" for line in body.splitlines())
        found = errors(f"{DECLARATIONS}fn f{SIGNATURE}:\n{lines}")
        assert {error.code for error in found} <= {"E0394", "E0395"}, f"seed {seed}\n{body}"
        wrong = problem(program, 1000)
        if found:
            rejected += wrong is not None
        else:
            accepted += 1
            assert wrong is None, f"seed {seed}: {wrong}\n{body}"
    # Both kinds of program have to be common, or the test shows little.
    assert accepted > 50
    assert rejected > 100


def test_every_small_program_agrees_with_the_model() -> None:
    lines = DECLARATIONS.splitlines()
    programs = []
    for index, program in enumerate(small_programs()):
        start = len(lines)
        lines += [f"fn f{index}{SIGNATURE}:", *(f"    {line}" for line in source(program).splitlines())]
        programs.append((range(start + 1, len(lines) + 1), program))
    found = {error.line for error in errors("\n".join(lines) + "\n")}
    accepted = [program for place, program in programs if found.isdisjoint(place)]
    assert len(accepted) > 80
    for program in accepted:
        assert (wrong := problem(program, 1000)) is None, f"{wrong}\n{source(program)}"
