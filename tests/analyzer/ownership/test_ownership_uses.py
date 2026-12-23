"""What a use of a variable does: read it, give it away, or name it again. docs/examples/04-expert/23-linear-types.sl."""

import pytest

from tests.analyzer.ownership.programs import Expected, check

CASES = [
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
t.commit()
return t.commit()
""",
        (3, "E0395", "`t` was finished by `commit` above"),
        id="twice",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
t.commit()
return t.n
""",
        (3, "E0395", "`t` was finished by `commit` above"),
        id="use after",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
t.commit() + t.n
return 1
""",
        (2, "E0395", "`t` was finished by `commit` above"),
        id="both in one expression",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
print(`{t.n} {t.commit()}`)
return 1
""",
        None,
        id="template",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let u = t
return u.commit()
""",
        (2, "E0395", "`t` is linear and cannot have a second name"),
        id="alias",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let u = Tx()
u := t
return u.commit()
""",
        (3, "E0395", "`t` is linear and cannot have a second name"),
        id="alias assign",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t: Option[Tx] = Tx()
let u = t ?? Tx()
return 1
""",
        (2, "E0395", "`t` is linear and cannot have a second name"),
        id="coalesce",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = 5
let g = min(t, 3)
return g
""",
        (2, "E0395", "`t` is affine and cannot have a second name"),
        id="min",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = 5
let g = any(t, 3)
return 1
""",
        (2, "E0395", "`t` is affine and cannot have a second name"),
        id="junction",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let (a, b) = (t, 1)
return 1
""",
        (2, "E0395", "`t` is linear and cannot have a second name"),
        id="destructure",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = 5
let u = 1
let v = 1
(u, v) := (t, u)
return 1
""",
        (4, "E0395", "`t` is affine and cannot have a second name"),
        id="destruct assign",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = 5
let v = 1
(t, v) := (3, 4)
return 1
""",
        (3, "E0395", "`t` is affine and cannot get another value"),
        id="destruct assign target",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
t := Tx()
return 1
""",
        (2, "E0395", "`t` is affine and cannot get another value"),
        id="reassign",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = 5
t += 1
return 1
""",
        (2, "E0395", "`t` is affine and cannot get another value"),
        id="compound op",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = 5
t++
return 1
""",
        (2, "E0395", "`t` is affine and cannot get another value"),
        id="incr",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
match t:
    other if c => print(other.n)
    _ => print(1)
return t.commit()
""",
        (3, "E0395", "`t` is linear and cannot have a second name"),
        id="match binds",
    ),
    pytest.param(
        "() -> Tx",
        """\
linear let t = Tx()
return t
""",
        None,
        id="returned",
    ),
    pytest.param(
        "() -> Result[Tx, string]",
        """\
linear let t = Tx()
return Ok(t)
""",
        None,
        id="ok returned",
    ),
    pytest.param(
        "() -> Tx",
        """\
linear let t: Option[Tx] = Tx()
return t ?? Tx()
""",
        None,
        id="coalesce return",
    ),
    pytest.param(
        "() -> Option[Tx]",
        """\
linear let t = Tx()
return t
""",
        None,
        id="option return",
    ),
    pytest.param(
        "() -> int64",
        """\
linear let t = 1
return t
""",
        None,
        id="conversion",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = 1
let u: int64 = t
return 1
""",
        (2, "E0395", "`t` is linear and cannot have a second name"),
        id="conversion alias",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let p = (t, 1)
return 1
""",
        None,
        id="tuple",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let m = {'a': t}
return 1
""",
        None,
        id="record",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let l: list[Tx] = []
l.append(t)
return t.n
""",
        (4, "E0395", "`t` was stored in another value above"),
        id="append",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let m: map[string, Tx] = {}
m.set('a', t)
return 1
""",
        None,
        id="map set",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let b = Box(Tx())
b.tx := t
return 1
""",
        None,
        id="field",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let b = Box(t)
return 1
""",
        (3, "E0394", "`t` is not finished when this `return` leaves the function"),
        id="ctor",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
print(look(t))
print(t.n)
drop(t)
return 1
""",
        None,
        id="self pass",
    ),
    pytest.param(
        "() -> list[int32]",
        """\
linear let t = [1]
print(t == [1])
return t
""",
        None,
        id="compare",
    ),
    pytest.param(
        "() -> list[int32]",
        """\
linear let t = [1]
for x in t:
    print(x)
return t
""",
        None,
        id="for over",
    ),
    pytest.param(
        "() -> list[int32]",
        """\
linear let t = [1]
let y = [...t]
return t
""",
        None,
        id="spread",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = 1
let m = [1]
print(m.contains(t))
return t
""",
        None,
        id="list contains",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = 5
print(t)
return 1
""",
        (3, "E0394", "`t` is not finished when this `return` leaves the function"),
        id="no finisher",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let g = lambda k: int32 => k + t.n
return t.commit()
""",
        (2, "E0395", "`t` is linear and cannot be used in a function or a handler inside this one"),
        id="lambda",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
fn g() -> int32:
    return t.n
return t.commit()
""",
        (3, "E0395", "`t` is linear and cannot be used in a function or a handler inside this one"),
        id="local fn",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let g = lambda t: Tx => t.n
return t.commit()
""",
        None,
        id="shadow param ok",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
fn g(k: int32 = t.n) -> int32:
    return k
return g()
""",
        (2, "E0395", "`t` is affine and cannot be used in a function or a handler inside this one"),
        id="default capture",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
fn g() -> int32:
    linear let t = Tx()
    return t.n
return g()
""",
        (3, "E0394", "`t` is not finished when this `return` leaves the function"),
        id="nested fn own",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear const t = Tx()
return t.commit()
""",
        None,
        id="const",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
let g = lambda x: Tx => x.commit()
return g(t) + g(t)
""",
        None,
        id="lambda called finishes",
    ),
    pytest.param(
        "(c: bool) -> bool",
        """\
affine let size = 5
return 1 < size < spent(size)
""",
        (2, "E0395", "`size` was finished by `spent` above"),
        id="chained comparison ends the value before",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return two(t, t.commit())
""",
        (2, "E0395", "`t` was finished by `commit` above"),
        id="argument ends one before it",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return two(n = t.commit(), tx = t)
""",
        (2, "E0395", "`t` was finished by `commit` above"),
        id="named argument ends another",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return two(c ? t : Tx(), t.commit())
""",
        (2, "E0395", "`t` was finished by `commit` above"),
        id="argument ends one of a ternary",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
let r = t.rolled(t.commit())
return 1
""",
        (2, "E0395", "`t` was finished by `commit` above"),
        id="argument ends the object",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = [1]
t.insert(clear(t), 3)
return 1
""",
        (2, "E0395", "`t` was finished by `clear` above"),
        id="argument ends the list",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
return (t == ended(t)) ? 1 : 0
""",
        (2, "E0395", "`t` was finished by `ended` above"),
        id="operand ends one before it",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let ((a, _), _) = ((t, 1), 2)
return a.commit()
""",
        (2, "E0395", "`t` is linear and cannot have a second name"),
        id="nested destructuring",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
let d = 0
let b = Tx()
linear let t = Tx()
(d, (b, _)) := (1, (t, 2))
return b.commit()
""",
        (4, "E0395", "`t` is linear and cannot have a second name"),
        id="nested destructuring assignment",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let (a, _) = ((t, 1), 2)
return 1
""",
        None,
        id="destructuring keeps a tuple",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let (_, a) = (t, 2)
return t.commit()
""",
        None,
        id="destructuring drops it",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return match (t, 1):
    (x, 1) => x.n
    _ => 1
""",
        (3, "E0395", "`t` is linear and cannot have a second name"),
        id="match on a tuple binds it",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let r = match (t, 1):
    (_, x) if c => x
    _ => 1
return t.commit()
""",
        None,
        id="match on a tuple binds another",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
return match (t, 1):
    (_, 1) => 7
    _ => 1
""",
        (2, "E0394", "`t` is not finished when this `return` leaves the function"),
        id="match on a tuple does not end it",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
return match [t]:
    [x] => x.n
    _ => 1
""",
        (3, "E0395", "`t` is affine and cannot have a second name"),
        id="match on a list",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t = Tx()
return match (t, 1):
    x if c => 1
    _ => 1
""",
        (3, "E0395", "`t` is affine and cannot have a second name"),
        id="match on a tuple binds all of it",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
affine let t: Union[Tx, int32] = 1
return match t:
    x: Tx => x.commit()
    x: int32 => x
""",
        (3, "E0395", "`t` is affine and cannot have a second name"),
        id="match on a union",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
for x in [t]:
    print(x.n)
return 1
""",
        (2, "E0395", "`t` is linear and cannot have a second name"),
        id="for over a literal",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
for _ in [t]:
    print(1)
return t.commit()
""",
        None,
        id="for over a literal without a name",
    ),
    pytest.param(
        "(c: bool) -> int32",
        """\
linear let t = Tx()
let b = boxed(t)
return b.tx.n
""",
        None,
        id="wrapper function",
    ),
]


@pytest.mark.parametrize(("signature", "body", "expected"), CASES)
def test_uses(signature: str, body: str, expected: Expected) -> None:
    check(signature, body, expected)
