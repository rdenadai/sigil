"""Element and payload types that a loop or `??` keeps across a `perform`.

Coverage program: docs/examples/04-expert/20-effects.sl.
"""

from pathlib import Path

import pytest

from src.module_compiler import compile_module_graph
from tests.cli.std_modules import analyze


SOURCE = """
from std.network.net import TcpStream

effect Ask:
    fn next(stream: TcpStream) -> TcpStream:
        ...

fn work(stream: TcpStream, held: Option[TcpStream], task: Task[int32]) -> TcpStream & {Ask}:
    BODY

fn main() -> None:
    print(1)
"""


@pytest.mark.parametrize(
    "body",
    [
        "for item in [stream]:\n        perform Ask.next(item)\n    return stream",
        "for item in [task]:\n        perform Ask.next(stream)\n    return stream",
        "return held ?? perform Ask.next(stream)",
        "let found: TcpStream = held ?? perform Ask.next(stream)\n    return found",
    ],
)
def test_handles_cross_a_perform_in_loops_and_defaults(tmp_path: Path, body: str) -> None:
    ir_text = compile_module_graph(*analyze(tmp_path, SOURCE.replace("BODY", body)))

    assert "work.effect." in ir_text
