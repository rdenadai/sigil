"""A handler can run the code after a performed effect twice, or never. docs/examples/04-expert/23-linear-types.sl."""

import pytest

from tests.analyzer.ownership.programs import Expected, check

CASES = [
    pytest.param(
        "() -> int32 & {Ask}",
        """\
linear let t = Tx()
let a = asks()
return t.commit()
""",
        (2, "E0394", "`t` is not finished before a call that performs `Ask`"),
        id="perform",
    ),
    pytest.param(
        "() -> int32 & {Ask}",
        """\
affine let t = Tx()
let a = asks()
return t.n
""",
        (3, "E0395", "`t` cannot be used after a call that performs `Ask`"),
        id="affine perform",
    ),
    pytest.param(
        "() -> int32 & {Ask}",
        """\
affine let t = Tx()
let a = asks()
return a
""",
        None,
        id="affine perform unused ok",
    ),
    pytest.param(
        "() -> int32 & {Ask}",
        """\
affine let t = Tx()
for i in range(2):
    print(t.n)
    let a = asks()
return 1
""",
        (3, "E0395", "`t` cannot be used in the next turn of the loop after a call that performs `Ask`"),
        id="perform loop",
    ),
    pytest.param(
        "() -> int32 & {Ask}",
        """\
affine let t = Tx()
drop(t, `{asks()}`)
return 1
""",
        (2, "E0395", "`t` cannot be used after a call that performs `Ask`"),
        id="perform in finishing args",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let a = handle asks() + t.n:
    effect Ask.ask(q) => resume 1
return t.commit()
""",
        (2, "E0395", "`t` cannot be used after a call that performs `Ask`"),
        id="hold local handler use",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let a = handle asks():
    effect Ask.ask(q) => resume 1
return t.commit()
""",
        None,
        id="handled ok",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let a = handle asks():
    effect Ask.ask(q) => resume t.n
return t.commit()
""",
        (3, "E0395", "`t` is linear and cannot be used in a function or a handler inside this one"),
        id="handler capture",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
return handle asks():
    effect Ask.ask(q):
        linear let t = Tx()
        return resume t.commit()
""",
        None,
        id="clause own",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
return handle asks():
    effect Ask.ask(q):
        linear let t = Tx()
        let k = resume 2
        return t.commit()
""",
        (4, "E0394", "`t` is not finished before `resume`"),
        id="clause own bad",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
return handle asks():
    effect Ask.ask(q):
        linear let t = Tx()
        abort t.n
""",
        (4, "E0394", "`t` is not finished when this `abort` leaves the handler"),
        id="clause abort",
    ),
    pytest.param(
        "() -> int32 & {Ask}",
        """\
linear let t = Tx()
let r = handle asks():
    effect Ask.ask(q):
        let k = asks()
        return resume k
return t.commit()
""",
        (4, "E0394", "`t` is not finished before a call that performs `Ask`"),
        id="clause performs outward",
    ),
    pytest.param(
        "() -> int32 & {Ask}",
        """\
affine let t = Tx()
let r = handle asks():
    effect Ask.ask(q) => resume perform Ask.ask(q)
return t.commit()
""",
        (4, "E0395", "`t` cannot be used after `perform Ask.ask`"),
        id="affine clause performs outward",
    ),
    pytest.param(
        "() -> int32 & {Ask}",
        """\
linear let t = Tx()
t.commit()
let r = handle asks():
    effect Ask.ask(q) => resume asks()
return r
""",
        None,
        id="clause performs after the end",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let r = handle (handle asks():
    effect Ask.ask(q) => resume asks()):
    effect Ask.ask(q) => resume 1
return t.commit()
""",
        None,
        id="outer handler takes the clause",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let r = handle (handle asks():
    effect Ask.ask(q) => resume asks()) + t.n:
    effect Ask.ask(q) => resume 1
return t.commit()
""",
        (3, "E0395", "`t` cannot be used after a call that performs `Ask`"),
        id="outer handler still holds",
    ),
    pytest.param(
        "() -> int32 & {Ask}",
        """\
affine let t = Tx()
let r = handle asks():
    effect Ask.ask(q):
        let k = handle asks():
            effect Ask.ask(q) => resume asks()
        return resume k
return t.commit()
""",
        (7, "E0395", "`t` cannot be used after a call that performs `Ask`"),
        id="clause performs in a nested clause",
    ),
    pytest.param(
        "() -> int32 & {Tell}",
        """\
affine let t = Tx()
let r = handle asks() + perform Tell.tell():
    effect Ask.ask(q) => resume 1
return t.commit()
""",
        (4, "E0395", "`t` cannot be used after `perform Tell.tell`"),
        id="inner hold does not hide an outer one",
    ),
    pytest.param(
        "() -> int32 & {Ask}",
        """\
affine let t = Tx()
let r = two(t, asks())
return r
""",
        (2, "E0395", "`t` cannot be used after a call that performs `Ask`"),
        id="argument performs",
    ),
]


@pytest.mark.parametrize(("signature", "body", "expected"), CASES)
def test_effects(signature: str, body: str, expected: Expected) -> None:
    check(signature, body, expected)
