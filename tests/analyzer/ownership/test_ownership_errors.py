"""`try`, `catch` and `finally`. docs/examples/04-expert/23-linear-types.sl."""

import pytest

from tests.analyzer.ownership.programs import Expected, check

CASES = [
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
try t.add(1)
return Ok(t.commit())
""",
        (2, "E0394", "`t` is not finished when this `try` leaves the function"),
        id="try leaves the function",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
affine let t = Tx()
try t.add(1)
return Ok(t.commit())
""",
        None,
        id="affine try",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let r = may()
return Ok(try r)
""",
        None,
        id="try result var",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
try:
    try t.add(1)
    t.commit()
catch e:
    t.rollback()
return Ok(1)
""",
        None,
        id="catch ok",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
try:
    try t.add(1)
    t.commit()
    let k = try may()
catch e:
    t.rollback()
return Ok(1)
""",
        (3, "E0394", "`t` is not finished when this `try` fails"),
        id="catch after commit",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
try:
    try t.add(1)
    t.commit()
catch e:
    print(e)
return Ok(1)
""",
        (6, "E0394", "`t` is not finished when an error is caught"),
        id="catch leaves open",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
try:
    try t.add(1)
    t.commit()
catch Err('a'):
    t.rollback()
return Ok(1)
""",
        (2, "E0394", "`t` is not finished when no `catch` takes the error"),
        id="partial catch",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
try:
    linear let t = Tx()
    try t.add(1)
    t.commit()
catch e:
    print(e)
return Ok(1)
""",
        (3, "E0394", "`t` is not finished when this `try` fails"),
        id="inner in try",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
try:
    try t.add(1)
    if c:
        return Ok(3)
finally:
    t.rollback()
return Ok(1)
""",
        None,
        id="finally ok",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
try:
    try t.add(1)
    if c:
        return Ok(t.commit())
finally:
    t.rollback()
return Ok(1)
""",
        (7, "E0395", "`t` was finished by `commit` above"),
        id="finally double",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
try:
    try t.add(1)
finally:
    print(1)
return Ok(t.commit())
""",
        (3, "E0394", "`t` is not finished when this `try` leaves the function"),
        id="finally not",
    ),
    pytest.param(
        "(c: bool) -> Result[int32, string]",
        """\
linear let t = Tx()
try:
    try:
        try t.add(1)
    finally:
        print(1)
finally:
    t.commit()
return Ok(1)
""",
        None,
        id="nested finally",
    ),
]


@pytest.mark.parametrize(("signature", "body", "expected"), CASES)
def test_errors(signature: str, body: str, expected: Expected) -> None:
    check(signature, body, expected)
