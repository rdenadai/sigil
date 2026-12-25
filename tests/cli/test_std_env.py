"""Types, effects, entry point and linking of `std.env`.

Coverage program: docs/examples/02-intermediate/22d-program-arguments.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.main import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze

USES = (
    "    let arguments: list[string] = env.args()\n"
    "    let home: Option[string] = env.get(name='HOME')\n"
    "    let variables: map[string, string] = env.vars()\n"
)


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(tmp_path, f"import std.env as env\n\nfn main() -> None:\n{USES}")


def test_async_code_can_call_every_export(tmp_path: Path) -> None:
    # None of them is Blocking, so a value of each fits a callable type without effects.
    analyze(
        tmp_path,
        f"import std.env as env\n\nasync fn main() -> None:\n{USES}"
        "    let lookup: Callable[string, Option[string]] = env.get\n",
    )


@pytest.mark.parametrize("main", ["fn main() -> None:\n", "async fn main() -> None:\n"])
def test_main_hands_its_arguments_to_std_env_first(tmp_path: Path, main: str) -> None:
    graph, analyses = analyze(tmp_path, f"import std.env as env\n\n{main}{USES}")
    ir_text = compile_module_graph(graph, analyses)
    entry = ir_text[ir_text.index("define i32 @main(i32 %.1, ptr %.2)") :]
    first_call = entry[entry.index("call ") :]
    first_calls = "call void @sigil_stack_watch()\n  call void @sigil_env_start(i32 %.1, ptr %.2)"
    assert first_call.startswith(first_calls)


def test_tests_run_without_arguments(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, "import std.env as env\n\ntest 'a':\n    assert env.args().len() == 0\n")
    assert "call void @sigil_env_start(i32 1, ptr %.2)" in compile_module_graph(graph, analyses, test_mode=True)


def test_other_programs_keep_a_main_without_arguments(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, "fn main() -> None:\n    print(1)\n")
    ir_text = compile_module_graph(graph, analyses)
    assert "define i32 @main()" in ir_text
    assert "sigil_env" not in ir_text
    assert not runtime_link_options(analyses, ENTRY_MODULE_KEY, ir_text)["environment"]


@pytest.mark.parametrize(
    "body", [f"fn main() -> None:\n{USES}", "fn main() -> None:\n    print(1)\n"], ids=["calls", "imports"]
)
def test_std_env_links_only_its_own_natives(tmp_path: Path, body: str) -> None:
    # A program that only imports std.env still keeps its arguments, so it links std.env too.
    graph, analyses = analyze(tmp_path, f"import std.env as env\n\n{body}")
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert options == {
        "async_runtime": False,
        "event_loop": False,
        "tls": False,
        "files": False,
        "environment": True,
        "shared_memory": False,
        "gzip": False,
        "sqlite": False,
        "workers": False,
        "matrices": False,
        "patterns": False,
        "properties": False,
        "generators": False,
        "optimize": False,
    }
