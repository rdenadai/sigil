"""Random functions with strings: the model gives what the compiled program gives, or stops where it stops, and the
program without its proven checks does the same, for all their arguments.

Coverage program: docs/examples/04-expert/32b-verified-strings.sl
"""

from __future__ import annotations

import re
from pathlib import Path
from random import Random

from src.verification.program import Program
from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.verification.test_exact_operations import Functions, _all, _Model, _program, _run_natively
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = [needs_z3, E2E_SKIP]

COUNT = 8
# Some have the same length, and some are the same text in another form.
LITERALS = ["''", "'a'", "'b'", "'ab'", r"'a\n'", r"'\u{61}'", "'é'", "`ab`"]

# Texts that look alike: a letter with an accent and the same in two characters, NUL, and a backslash that is no escape.
ALIKE = [r"'\u{e9}'", r"'e\u{301}'", "'e'", r"'\u{0}'", r"'\u{0}a'", "''", r"'\n'", r"'\\n'", r"'\u{a}'", "'n'"]
TEXTS = ["\u00e9", "e\u0301", "e", "\0", "\0a", "", "\n", "\\n", "\n", "n"]


class _Writer:
    """Statements that change a number `c`, the strings `s` and `t`, and a list `x` of strings."""

    def __init__(self, seed: int) -> None:
        self.random = Random(seed)

    def text(self) -> str:
        choose = self.random.choice
        plain = choose(["s", "t", "t", "word(a)", "word(c)", *self.random.sample(LITERALS, 2)])
        return choose([plain, plain, f"({self.condition()} ? {plain} : {choose(LITERALS)})", "x.get(0)"])

    def number(self) -> str:
        divisor = self.random.choice(["(s.len() + 1)", "(t.len())", "(x.len() - 2)", "(len(s) + t.len())"])
        return self.random.choice(["a", "c", f"b // int8{divisor}", f"c // int8{divisor}"])

    def condition(self) -> str:
        choose = self.random.choice
        first, second = choose("st"), choose(["s", "t", *LITERALS])
        return choose(
            [
                f"{first} == {second}",
                f"{first} != {second}",
                f"{second} in x",
                f"{first}.len() > {choose(['0', '1', 't.len()'])}",
                f"Word {{ text: {first}, size: a }} == Word {{ text: {second}, size: b }}",
            ]
        )

    def statement(self) -> str:
        choose = self.random.choice
        name, text, other = choose("st"), self.text(), choose(LITERALS[:-1])
        return choose(
            [
                f"{name} := {text}",
                f"x.append({text})",
                f"x.set({choose('01')}, {text})",
                f"c := {self.number()}",
                f"{name} := match {text}:\n        {other} => 'b'\n        'b' or 'ab' if a > c => t\n        _ => s",
                f"c := match (s, {name}):\n        ({other}, _) => a\n        (_, 'a') => {self.number()}\n        _ => b",
            ]
        )

    def function(self) -> tuple[list[str], str, str]:
        lines = ["let c = a // 3", "let s = word(b)", f"let t = {self.random.choice(LITERALS)}", "let x = [s, 'a']"]
        for _ in range(3):
            lines.append(f"if {self.condition()}:\n        {self.random.choice(['t := s', 'c := b', 's := word(c)'])}")
            lines.append(self.statement())
        lines.append(f"return {self.condition()} ? {self.number()} : c")
        return ["int8", "int8"], "int8", "\n    ".join(lines)


def test_random_functions_with_strings_do_what_the_model_and_the_proofs_say(tmp_path: Path) -> None:
    functions: Functions = {f"random_{seed}": _Writer(seed).function() for seed in range(COUNT)}
    expected, _ = _run_natively(tmp_path, functions)
    assert sum(any(value is not None for value in values) for values in expected.values()) > COUNT // 2
    assert sum(None in values for values in expected.values()) > 1
    program = Program(*analyze(tmp_path, _program(functions)))
    differences = {name: _Model(program, name, functions).differences(expected[name]) for name in functions}
    assert {name: text for name, text in differences.items() if text} == {}
    found, said = _run_natively(tmp_path, functions, "--verify=remove", "--optimize")
    assert [name for name in functions if found[name] != expected[name]] == []
    removed = re.search(r"removed (\d+) check\(s\)", said)
    assert removed is not None and int(removed[1]) > COUNT, said


def test_literals_that_look_alike_stay_apart(tmp_path: Path) -> None:
    pick = "".join(f"a == {index} ? {text} : " for index, text in enumerate(ALIKE)) + "'other'"
    functions: Functions = {}
    for index, text in enumerate(ALIKE):
        # The solver knows both literals, and stops where the program does: where they are equal.
        equal = " or ".join(f"a == {at}" for at, other in enumerate(TEXTS) if other == TEXTS[index])
        body = f"ensures (result == 1) == ({equal})\n    let s = {pick}\n    return s == {text} ? 1 : 0"
        functions[f"same_{index}"] = ["int8"], "int8", body
        functions[f"part_{index}"] = ["int8"], "int8", f"let s = {pick}\n    return int8(6 // (s.len() - {text}.len()))"
    expected, _ = _run_natively(tmp_path, functions, others="")
    found, said = _run_natively(tmp_path, functions, "--verify=remove", "--optimize", others="")
    assert found == expected
    for index, text in enumerate(TEXTS):
        first = _all("int8").index(0)
        assert expected[f"same_{index}"][first : first + len(TEXTS)] == [int(other == text) for other in TEXTS]
        lengths = [len(other) - len(text) for other in TEXTS]
        assert expected[f"part_{index}"][first : first + len(TEXTS)] == [6 // n if n else None for n in lengths]
    # Each `ensures` is proven, and each division that can stop the program is not.
    assert "prove that `ensures" not in said
    assert said.count("this divisor is not 0") == len(ALIKE)
    removed = re.search(r"removed (\d+) check\(s\)", said)
    assert removed is not None and int(removed[1]) >= len(ALIKE), said
