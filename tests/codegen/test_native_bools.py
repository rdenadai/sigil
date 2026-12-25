"""The bits of `bool` values that cross between generated code and the C runtime, which reads whole bytes.

LLVM defines only the lowest bit of an `i1` and may leave anything in the others, unless the function says `zeroext`.
Coverage program: docs/examples/04-expert/21c-async-files.sl.
"""

import re
from pathlib import Path

from src.module_compiler import compile_module_graph
from tests.cli.std_modules import analyze

SOURCE = """import std.files.io as io
from std.files.io import IoError

async fn main() -> Result[None, IoError]:
    let numbers = [3, 1, 2]
    numbers.sort()
    let flags = [numbers.get(0) == 3]
    print(flags.contains(true))
    for number in 0..=numbers.get(1):
        print(number)
    try await io.write_text('numbers', 'x', atomic=numbers.get(0) > 1)
    return Ok(None)
"""


def test_every_small_argument_of_the_runtime_is_extended(tmp_path: Path) -> None:
    ir_text = compile_module_graph(*analyze(tmp_path, SOURCE))
    # The fields that a pointer leads to are no arguments.
    ir_text = re.sub(r"\{.*\}\*", "%fields*", ir_text)
    natives = re.findall(r'^declare [^\n]*@"?(sigil_(?!module_)\w+)"?\((.*)\)$', ir_text, re.MULTILINE)
    small = {
        name: found
        for name, parameters in natives
        if (found := re.findall(r"(?:^|, )(i[18]\b(?!\*)[^,]*)", parameters))
    }
    assert {"sigil_io_write_text", "sigil_list_sort"} <= set(small)
    for name, parameters in small.items():
        assert all("zeroext" in parameter for parameter in parameters), (name, parameters)


def test_the_answers_that_the_runtime_asks_for_are_extended(tmp_path: Path) -> None:
    ir_text = compile_module_graph(*analyze(tmp_path, SOURCE))
    answers = re.findall(r'^define (.*)@"[^"]*sigil\.typeops\.[^"]*(?:equal|freeze)"\(', ir_text, re.MULTILINE)
    assert answers and set(answers) == {"zeroext i1 "}, set(answers)
