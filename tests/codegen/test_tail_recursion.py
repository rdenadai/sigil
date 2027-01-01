"""Loop lowering for docs/examples/04-expert/30d-tail-recursion.sl."""

from llvmlite import binding
import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def compile_ir(source: str) -> str:
    tokens = Lexer("tail.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    text = CodeGenerator(analysis).generate()
    binding.parse_assembly(text).verify()
    return text


@pytest.mark.parametrize("contract", ["", "    requires n >= 0\n", "    decreases n\n"])
def test_conditional_loop_has_no_recursive_call(contract: str) -> None:
    text = compile_ir(f"""fn walk(n: int32) -> int32:
{contract}    let next = n - 1
    return n == 0 ? 7 : walk(next)

fn main() -> None:
    print(walk(10))
""")
    name = "walk$contract$body" if contract else "walk"
    body = text.split(f'define i32 @"sigil__{name}"')[1].split("\n}")[0]
    assert "tail.entry" in body
    assert 'call i32 @"sigil__walk' not in body


def test_only_the_outer_return_is_in_tail_position() -> None:
    text = compile_ir("""fn walk(n: int32) -> int32:
    if n <= 0:
        return 0
    return walk(walk(n - 1))

fn main() -> None:
    print(walk(2))
""")
    assert text.count('call i32 @"sigil__walk"') == 2  # main and argument


def test_pending_postcondition_cannot_be_dropped() -> None:
    text = compile_ir("""fn walk(n: int32) -> int32:
    ensures result >= n
    return n == 0 ? 0 : walk(n - 1)

fn main() -> None:
    print(walk(1))
""")
    assert "tail.entry" not in text


def test_both_arms_recur_and_one_step_is_charged_per_edge() -> None:
    from src.comptime.instrument import instrument

    text = compile_ir("""fn walk(n: int32) -> int32:
    return n == 0 ? walk(1) : walk(0)

fn main() -> None:
    print(walk(0))
""")
    counted, _ = instrument(text, {})
    body = counted.split('define i32 @"sigil__walk"')[1].split("\n}")[0]
    assert body.count("call void @sigil.comptime.step()") == 3  # entry and two back edges


def test_local_storage_inside_step_is_reclaimed() -> None:
    text = compile_ir("""fn walk(n: int32) -> int32:
    if n > 0:
        let next = n - 1
        return walk(next)
    return 0

fn main() -> None:
    print(walk(1))
""")
    assert "alloca" not in text.split("entry:\n", 2)[-1].split("\n}")[0]


def test_ordinary_cleanup_and_per_edge_behavior() -> None:
    text = compile_ir("""fn walk(n: int32) -> int32:
    if n == 0:
        return 0
    if n == 1:
        let items: list[int32] = [n]
        print(items.len())
        return walk(0)
    return walk(n - 1)

fn main() -> None:
    print(walk(2))
""")
    assert text.count('call i32 @"sigil__walk"') == 2
    assert "tail.entry" in text


def test_nested_match_slots_are_outside_the_loop() -> None:
    text = compile_ir("""fn walk(n: int32) -> None:
    if n > 0:
        match n:
            1 => walk(0)
            _ => walk(n - 1)

fn main() -> None:
    walk(1)
""")
    body = text.split('define void @"sigil__walk"')[1].split("\n}")[0]
    setup, loop = body.split('br label %"entry"', 1)
    assert "alloca" in setup
    assert "alloca" not in loop
    assert loop.count('br label %"entry"') == 2
    assert "llvm.stackrestore" not in body


DEEP_RECURSION = """fn walk(n: int32, acc: int32) -> int32:
    return n == 0 ? acc : walk(n - 1, acc + 1)

const DEEP = comptime walk(500000, 0)

fn main() -> None:
    print(DEEP)
"""


def test_comptime_uses_same_loop(tmp_path, runner) -> None:
    from tests.comptime.programs import constants

    found = constants(
        tmp_path,
        runner,
        DEEP_RECURSION,
    )
    assert found["DEEP"] == "500000"


def test_unsafe_arm_does_not_disable_ordinary_sibling() -> None:
    text = compile_ir("""fn walk(n: int32) -> int32:
    if n < 0:
        unsafe:
            return walk(0)
    if n == 0:
        return 0
    return walk(n - 1)

fn main() -> None:
    print(walk(2))
""")
    assert text.count('call i32 @"sigil__walk"') == 2
    assert "tail.entry" in text
