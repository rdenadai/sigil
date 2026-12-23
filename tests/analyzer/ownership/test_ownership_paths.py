"""Branches, and the end of a function or a block. docs/examples/04-expert/23-linear-types.sl."""

import pytest

from tests.analyzer.ownership.programs import Expected, check

CASES = [
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return t.commit()
""",
        None,
        id="commit once",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return t.n
""",
        (2, "E0394", "`t` is not finished when this `return` leaves the function"),
        id="never",
    ),
    pytest.param(
        "() -> None",
        """\
linear let t = Tx()
t.n += 1
""",
        (1, "E0394", "`t` is not finished at the end of `f`"),
        id="end of fn",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
return t.n
""",
        None,
        id="affine never",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
if c:
    t.commit()
return t.rollback()
""",
        (2, "E0394", "`t` is not finished when `c` is false"),
        id="one branch only",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
if c:
    t.commit()
else:
    t.rollback()
return 1
""",
        None,
        id="if else ok",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
if c:
    return t.commit()
return t.rollback()
""",
        None,
        id="if return ok",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
if c:
    t.commit()
else if t.n > 3:
    print(1)
else:
    t.rollback()
return 1
""",
        (4, "E0394", "`t` is not finished when this condition is true"),
        id="elif missing",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
if c:
    t.commit()
return t.n
""",
        (4, "E0395", "`t` was finished by `commit` above"),
        id="affine if",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return match t.add(1):
    Ok(_) => t.commit()
    Err(reason) => 3
""",
        (4, "E0394", "`t` is not finished when the match takes `Err(reason)`"),
        id="match",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return match t.add(1):
    Ok(_) => t.commit()
    Err(reason) => t.rollback()
""",
        None,
        id="match ok",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
match t.add(1):
    Ok(_) => print(1)
    Err(e) => t.rollback()
return 2
""",
        (3, "E0394", "`t` is not finished when the match takes `Ok(_)`"),
        id="return in arm",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return match t.n:
    k if t.commit() > 0 => 1
    _ => t.rollback()
""",
        (4, "E0395", "`t` was finished by `commit` above"),
        id="guard",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return c ? t.commit() : t.rollback()
""",
        None,
        id="ternary ok",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return c ? t.commit() : 1
""",
        (2, "E0394", "`t` is not finished when `c` is false"),
        id="ternary bad",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
if c and t.commit() > 1:
    print(1)
return 1
""",
        (2, "E0394", "`t` is not finished when the `and` does not need this operand"),
        id="short circuit",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
if t.add(1) == Ok(None) and t.n > 0 or c:
    return t.commit()
return t.rollback()
""",
        None,
        id="unwrap condition",
    ),
    pytest.param(
        "() -> Tx",
        """\
linear let t = Tx()
let m: Option[Tx] = None
return m ?? t
""",
        (3, "E0394", "`t` is not finished when the value before `??` is used"),
        id="coalesce right",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t: Option[Tx] = Tx()
t?.commit()
return 1
""",
        None,
        id="safe",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t: Option[Tx] = Tx()
t?.commit()
t?.commit()
return 1
""",
        (3, "E0395", "`t` was finished by `commit` above"),
        id="safe twice",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
if c:
    assert false
return t.commit()
""",
        None,
        id="assert false",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return t.commit()
t.n
""",
        None,
        id="dead code",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let a = Tx()
linear let b = Tx()
a.commit()
return b.n
""",
        (4, "E0394", "`b` is not finished when this `return` leaves the function"),
        id="two vars",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
if c:
    linear let t = Tx()
    t.n += 1
return 1
""",
        (2, "E0394", "`t` is not finished at the end of its block"),
        id="inner block",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return match 1:
    0 if t.commit() > 5 => 1
    _ => 2
""",
        (3, "E0394", "`t` is not finished when the value does not match `0`"),
        id="guard of a pattern that can fail",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return match 1:
    k if t.commit() > 5 => 1
    _ => 2
""",
        None,
        id="guard of a pattern that cannot fail",
    ),
]


@pytest.mark.parametrize(("signature", "body", "expected"), CASES)
def test_paths(signature: str, body: str, expected: Expected) -> None:
    check(signature, body, expected)
