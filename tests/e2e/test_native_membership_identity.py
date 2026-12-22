from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_with_asan


pytestmark = E2E_SKIP


@pytest.mark.parametrize("options", [(), ("--optimize",)])
def test_membership_uses_container_semantics(tmp_path: Path, options: tuple[str, ...]) -> None:
    program = tmp_path / "membership.sl"
    program.write_text(
        r"""fn main() -> None:
    let values: list[int64] = [1, 2]
    print(byte(2) in values)
    print(3 not in values)
    print(2 ∈ ![1, 2])
    print(2 in {1, 2})
    print('é' in 'café')
    print('\0b' in 'a\0b')
    print('' in '')
    print('a' not in '')
    let entries = {1: 'one', 2: 'two'}
    print(2 in entries)
    print(3 not in entries)
    print(4 not in {1: 3, 2: 4})
    print(entries.contains('one', by='value'))
    print(false in [false])
    let optional: list[Option[int32]] = [None, 3]
    print(None in optional)
    print(3 in optional)
    print(3 in range(1, 6, 2))
    print(4 not in range(1, 6, 2))
    print(3 in range(5, 0, -2))
    print(1 in (3..=1))
    print(1 not in (3..1))
    print(9223372036854775807 in (-9223372036854775808..=9223372036854775807))
""",
        encoding="utf-8",
    )
    result = compile_program(program, tmp_path / "build", *options, "--run")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n" * 21


@pytest.mark.parametrize("options", [(), ("--optimize",)])
def test_identity_distinguishes_aliases_from_equal_objects(tmp_path: Path, options: tuple[str, ...]) -> None:
    program = tmp_path / "identity.sl"
    program.write_text(
        """class Box:
    value: int32

    fn new(value: int32):
        self.value = value

fn main() -> None:
    let box = Box(1)
    let alias = box
    let other = Box(1)
    print(box is alias)
    print(box is not other)
    print(1 is 1)
    print(1 is not 2)
    let absent: Option[int32] = None
    let present: Option[int32] = 1
    print(absent is None)
    print(None is not present)
""",
        encoding="utf-8",
    )
    result = compile_program(program, tmp_path / "build", *options, "--run")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n" * 6


def test_membership_resumes_after_effectful_operand(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Read:
    fn values() -> list[int32]:
        ...

fn needle() -> int32:
    print(7)
    return 1

fn contains() -> bool & {Read}:
    return needle() in (perform Read.values())

fn main() -> None:
    let result: bool = handle contains():
        effect Read.values():
            print(8)
            return resume [1, 2]
    print(result)
""",
        "7\n8\ntrue\n",
    )
