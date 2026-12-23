"""Loops, iterators and generators. docs/examples/04-expert/23-linear-types.sl."""

import pytest

from tests.analyzer.ownership.programs import Expected, check

CASES = [
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
for i in range(3):
    t.commit()
return 1
""",
        (3, "E0395", "`t` is finished by `commit` in a loop that can run again"),
        id="loop finish",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
loop t.commit() > 1:
    print(1)
return 1
""",
        (2, "E0395", "`t` is finished by `commit` in a loop that can run again"),
        id="loop cond",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
loop:
    if t.n > 3:
        t.commit()
        break
    t.n += 1
return 1
""",
        None,
        id="loop break",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
for i in range(3):
    if t.n > 3:
        t.commit()
        break
    t.n += 1
return 1
""",
        (2, "E0394", "`t` is not finished when the loop ends"),
        id="for break",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
for i in range(3):
    if t.n > 3:
        return t.commit()
return t.rollback()
""",
        None,
        id="for return",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
loop:
    if c:
        t.commit()
        continue
    break
return 1
""",
        (4, "E0395", "`t` is finished by `commit` in a loop that can run again"),
        id="while used after continue",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
for i in range(3):
    linear let t = Tx()
    if i == 1:
        continue
    t.commit()
return 1
""",
        (4, "E0394", "`t` is not finished when this `continue` runs"),
        id="declared in loop",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
for i in range(3):
    linear let t = Tx()
    if i == 1:
        t.rollback()
        continue
    t.commit()
return 1
""",
        None,
        id="declared in loop ok",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
for i in range(3):
    try:
        if c:
            break
    finally:
        print(1)
t.commit()
return Ok(1)
""",
        None,
        id="break via finally",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
for i in range(3):
    try:
        if c:
            break
    finally:
        t.commit()
return Ok(1)
""",
        (7, "E0395", "`t` is finished by `commit` in a loop that can run again"),
        id="finally in loop finishing",
    ),
    pytest.param(
        "() -> Result[int32, PipelineError]",
        """\
linear let t = Tx()
for x in iter([1, 2]):
    print(x)
return Ok(t.commit())
""",
        (2, "E0394", "`t` is not finished when the iterator of this loop leaves the function"),
        id="iter loop",
    ),
    pytest.param(
        "() -> Iterator[int32]",
        """\
linear let t = Tx()
yield 1
t.commit()
""",
        (2, "E0394", "`t` is not finished at this `yield`, which can be the last one"),
        id="yield",
    ),
    pytest.param(
        "() -> Iterator[int32]",
        """\
affine let t = Tx()
yield 1
t.commit()
""",
        None,
        id="gen affine",
    ),
    pytest.param(
        "() -> Iterator[Tx]",
        """\
affine let t = Tx()
yield t
""",
        (2, "E0395", "`t` is affine and cannot have a second name"),
        id="gen yield it",
    ),
]


@pytest.mark.parametrize(("signature", "body", "expected"), CASES)
def test_loops(signature: str, body: str, expected: Expected) -> None:
    check(signature, body, expected)
