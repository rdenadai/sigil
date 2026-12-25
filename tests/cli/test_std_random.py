"""Types, purity, and linking of `std.numbers.random`.

Coverage program: docs/examples/02-intermediate/26-random.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts, runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.numbers.random as random\nimport std.concurrent.worker as worker\nfrom std.numbers.random import RandomError, Rng\n\n"
MAIN = "\nfn main() -> None:\n    print(1)\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}fn main() -> Result[None, RandomError]:\n"
        "    let rng: Rng = random.seeded(1)\n"
        "    let whole: int64 = rng.int_between(low=1, high=6)\n"
        "    let part: float64 = rng.float()\n"
        "    let coin: bool = rng.bool()\n"
        "    let word: string = rng.choice(['a'])\n"
        "    let some: list[string] = rng.sample(['a'], 1)\n"
        "    rng.shuffle(some)\n"
        "    let other: Rng = random.from_system()\n"
        "    let key: list[byte] = try random.secure_bytes(16)\n"
        "    return Ok(None)\n",
    )


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("return random.from_system().bool()", "calls 'system_seed', which works outside of the program"),
        ("let key = random.secure_bytes(1)\n    return true", "'secure_bytes', which works outside of the program"),
        ("return rng.bool()", "changes its parameter 'rng'"),
    ],
)
def test_the_system_and_a_given_generator_are_not_pure(tmp_path: Path, body: str, message: str) -> None:
    assert message in errors(tmp_path, f"{IMPORTS}pure fn draw(rng: Rng) -> bool:\n    {body}\n{MAIN}")


def test_a_pure_function_draws_from_a_generator_of_its_own(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        f"{IMPORTS}pure fn roll(seed: int64) -> int64:\n    let rng = random.seeded(seed)\n"
        f"    return rng.int_between(1, 6) + rng.int_between(1, 6)\n{MAIN}",
    )


def test_a_generator_does_not_go_to_a_worker(tmp_path: Path) -> None:
    program = (
        f"{IMPORTS}fn draw(rng: Rng) -> int64:\n    return rng.int_between(1, 6)\n\n"
        "fn main() -> None:\n    let started = worker.spawn(draw, random.seeded(1))\n"
    )
    assert "Type 'Rng' is not sendable between workers" in errors(tmp_path, program)


@pytest.mark.parametrize(
    ("call", "clause"),
    [
        ("int_between(6, 1)", "breaks the contract of 'int_between': requires low <= high"),
        ("system_seed()", "system_seed"),
    ],
)
def test_wrong_calls_are_errors(tmp_path: Path, call: str, clause: str) -> None:
    owner = "random" if call.startswith("system") else "random.seeded(1)"
    assert clause in errors(tmp_path, f"{IMPORTS}fn main() -> None:\n    {owner}.{call}\n")


def test_std_random_links_no_event_loop(tmp_path: Path) -> None:
    source = (
        "import std.numbers.random as random\n\nfn main() -> None:\n    print(random.from_system().float() < 1.0)\n"
    )
    graph, analyses = analyze(tmp_path, source)
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert options == RuntimeParts(environment=True)
