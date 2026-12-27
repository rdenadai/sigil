"""Check lexical local callables with the Sigil frontend."""

import json
from pathlib import Path

import pytest

from src.frontend.process import NativeFrontend
from src.module_graph import STD_MODULE_ROOT


def check_local_functions(root: Path, source: str) -> list[dict[str, object]]:
    frontend = NativeFrontend.configured()
    assert frontend is not None
    entry = root / "main.sl"
    entry.write_text(source, encoding="utf-8")
    checked = frontend.run("check", ["--format=json", str(entry)], b"", str(entry))
    assert (checked.returncode, checked.stderr) == (0, b"")
    return json.loads(checked.stdout)["diagnostics"]


def test_native_checks_captures_recursion_and_returned_callables(native_frontend: None, tmp_path: Path) -> None:
    diagnostics = check_local_functions(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

fn creator(base: int32) -> Callable[int32, int32]:
    fn add(value: int32) -> int32:
        return base + value
    return add

fn main():
    let adder = creator(10)
    let counter = Counter()
    fn sum_to(value: int32) -> int32:
        if value == 0:
            return 0
        counter.value += 1
        return value + sum_to(value - 1)
    print(adder(sum_to(3)))
""",
    )
    assert diagnostics == []


@pytest.mark.parametrize("assignment", ["base := 3", "base += 3", "base++", "(base, other) := (3, 4)"])
def test_native_rejects_assignment_to_captured_values(native_frontend: None, tmp_path: Path, assignment: str) -> None:
    [diagnostic] = check_local_functions(
        tmp_path,
        "fn main():\n    let base = 1\n    let other = 2\n    fn change():\n        " + assignment + "\n    change()\n",
    )
    assert diagnostic["code"] == "E0366"
    assert diagnostic["message"] == "Cannot assign to captured variable 'base'"


def test_native_does_not_inherit_the_enclosing_loop_in_a_local_function(native_frontend: None, tmp_path: Path) -> None:
    [diagnostic] = check_local_functions(
        tmp_path,
        """fn main():
    loop true:
        fn stop():
            break
        stop()
        break
""",
    )
    assert diagnostic["code"] == "E0370"
    assert diagnostic["message"] == "break outside loop"


def test_native_checks_local_defaults_and_named_arguments(native_frontend: None, tmp_path: Path) -> None:
    diagnostics = check_local_functions(
        tmp_path,
        """fn main():
    let base = 6
    fn add(first: int32 = base, second: int32 = first) -> int32:
        return first + second
    fn use(base: int32) -> int32:
        return add(second=base)
    print(add())
    print(use(9))
""",
    )
    assert diagnostics == []


def test_native_local_generic_references_and_calls_record_concrete_arguments(native_frontend: None) -> None:
    frontend = NativeFrontend.configured()
    assert frontend is not None
    body = """fn main():
    fn identity[T](value: T) -> T:
        return value
    let written: Callable[int32, int32] = identity[int32]
    let inferred: Callable[string, string] = identity
    print(written(3))
    print(inferred('text'))
    print(identity(true))
"""
    prelude = (STD_MODULE_ROOT / "language/core.sl").read_bytes().hex()
    packet = f"sigil-native-analysis/1\n{prelude}\n$entry\t{body.encode().hex()}"
    result = frontend.run("semantic-wire", ["-"], packet.encode(), "<locals>")
    assert (result.returncode, result.stderr) == (0, b"")
    assert b"UNSUPPORTED\t" not in result.stdout
    assert b"SEMANTIC\t" not in result.stdout
    lines = [line.split(b"\t") for line in result.stdout.splitlines()]
    specializations = {
        (fields[1], int(fields[2]), int(fields[3]), bytes.fromhex(fields[5].decode()), bytes.fromhex(fields[8].decode()))
        for fields in lines
        if fields[0] == b"SPECIALIZED_CALL"
    }
    assert specializations == {
        (b"Identifier", 4, body.splitlines()[3].index("identity") + 1, b"identity", b"int32"),
        (b"Identifier", 5, body.splitlines()[4].index("identity") + 1, b"identity", b"string"),
        (b"CallExpression", 8, body.splitlines()[7].index("identity") + 1, b"identity", b"bool"),
    }


def test_native_rejects_an_expanding_recursive_local_specialization(native_frontend: None, tmp_path: Path) -> None:
    [diagnostic] = check_local_functions(
        tmp_path,
        """fn main():
    fn repeated[T](value: T):
        repeated([value])
    repeated(1)
""",
    )
    assert diagnostic["code"] == "E0379"
