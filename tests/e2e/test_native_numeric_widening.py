"""Numeric widening for docs/examples/01-basics/08-builtins-and-casts.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            """fn f(v: int64) -> int64:
    return v

fn main() -> None:
    let i: int32 = 4
    print(f(i))
    print(f(-i))
    print(f(i + 1))
    print(f(7))
""",
            "4\n-4\n5\n7\n",
            id="function",
        ),
        pytest.param(
            """fn f(v: int32) -> int64:
    return v

fn main() -> None:
    let i: int32 = 4
    print(f(i))
""",
            "4\n",
            id="returned_integer",
        ),
        pytest.param(
            """fn f(v: float64) -> bool:
    return v == float64(4.0)

fn g(v: float32) -> float64:
    return v

fn main() -> None:
    let i: int32 = 4
    print(f(i))
    let w: int64 = 4
    print(f(w))
    print(f(float32(4.0)))
    print(f(g(i)))
""",
            "true\ntrue\ntrue\ntrue\n",
            id="floats",
        ),
        pytest.param(
            """fn f(v: int64) -> int64:
    return v

fn main() -> None:
    let i: int32 = 4
    print(f(byte(200)))
    print(f(int8(-3)))
""",
            "200\n-3\n",
            id="byte_and_int8",
        ),
        pytest.param(
            """fn f(v: complex) -> complex:
    return v

fn main() -> None:
    let i: int32 = 4
    print(f(i))
""",
            "4+0i\n",
            id="complex_parameter",
        ),
        pytest.param(
            """fn same[T](v: T) -> T:
    return v

fn twice[T](v: T) -> T:
    return same[T](v)

fn main() -> None:
    let i: int32 = 4
    print(same[int64](i))
    print(twice[int64](i))
    print(same[float64](i) == float64(4.0))
    print(same[int32](i))
""",
            "4\n4\ntrue\n4\n",
            id="generic_function",
        ),
        pytest.param(
            """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v

    fn put(self, v: T) -> None:
        self.v := v

fn main() -> None:
    let i: int32 = 4
    let b: Box[int64] = Box[int64](i)
    print(b.v)
    b.put(i + 1)
    print(b.v)
""",
            "4\n5\n",
            id="generic_class",
        ),
        pytest.param(
            """class A:
    pub v: int64
    fn new(v: int64):
        self.v = v

    fn put(self, v: int64) -> None:
        self.v := v

    static fn make(v: int64) -> int64:
        return v

class B(A):
    fn new(v: int32):
        super(v)

fn main() -> None:
    let i: int32 = 4
    let b = A(i)
    print(b.v)
    b.put(i + 1)
    print(b.v)
    print(A.make(i))
    print(B(i).v)
""",
            "4\n5\n4\n4\n",
            id="constructors",
        ),
        pytest.param(
            """fn d() -> int32:
    return 6

fn f(a: int64, b: int64 = d()) -> int64:
    return a * int64(10) + b

fn main() -> None:
    let i: int32 = 4
    print(f(i))
    print(f(b=i, a=1))
""",
            "46\n14\n",
            id="named_and_default",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 4
    let f = lambda v: int64 -> int64 => v
    print(f(i))
    let g: Callable[int64, int64] = f
    print(g(i))
    fn inner(v: int64) -> int64:
        return v + int64(i)
    print(inner(i))
""",
            "4\n4\n8\n",
            id="closures",
        ),
        pytest.param(
            """fn f(v: int64) -> int64:
    let n: int32 = 0
    if v == int64(0):
        return 0
    return f(n)

fn main() -> None:
    let i: int32 = 4
    print(f(i))
""",
            "0\n",
            id="recursion",
        ),
        pytest.param(
            """fn f(v: int64) -> int64:
    return v

fn main() -> None:
    let i: int32 = 4
    print(i |> f)
""",
            "4\n",
            id="pipe",
        ),
        pytest.param(
            """protocol P:
    fn put(self, v: int64) -> int64

class A:
    fn put(self, v: int64) -> int64:
        return v

fn go(p: P, i: int32) -> int64:
    return p.put(i)

fn main() -> None:
    let i: int32 = 4
    print(go(A(), i))
""",
            "4\n",
            id="protocol",
        ),
        pytest.param(
            """effect E:
    fn put(v: int64) -> int64:
        ...

fn add(v: int64, w: int64) -> int64 & {E}:
    let r: int64 = perform E.put(v)
    return r + w

fn go(i: int32) -> int64 & {E}:
    let r: int64 = add(i, i)
    return r

fn main() -> None:
    let i: int32 = 4
    let r: int64 = handle go(i):
        effect E.put(v) => resume v
    print(r)
""",
            "8\n",
            id="effectful_call",
        ),
        pytest.param(
            """effect E:
    fn put(v: int64) -> int64:
        ...

fn go(i: int32) -> int64 & {E}:
    let r: int64 = perform E.put(i)
    return r

fn main() -> None:
    let i: int32 = 4
    let r: int64 = handle go(i):
        effect E.put(v) => resume i
    print(r)
""",
            "4\n",
            id="perform_and_resume",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 4
    let x: int64 = i
    x := i + 1
    print(x)
    let y: float64 = i
    y := i
    print(y == float64(4.0))
    x += int64(i)
    print(x)
""",
            "5\ntrue\n9\n",
            id="variables",
        ),
        pytest.param(
            """class A:
    pub v: int64
    pub c: Option[complex]
    fn new(v: int64):
        self.v = v
        self.c = None

fn main() -> None:
    let i: int32 = 4
    let a = A(i)
    a.v := i + 1
    print(a.v)
""",
            "5\n",
            id="class_field",
        ),
        pytest.param(
            """record R:
    v: int64
    f: float64

fn main() -> None:
    let i: int32 = 4
    let r = R {v: i, f: i}
    print(r.v)
    print(r.f == float64(4.0))
""",
            "4\ntrue\n",
            id="record_fields",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 4
    let a: list[int64] = [i, 1]
    a.append(i)
    print(a)
    let k = 'k'
    let m: map[string, int64] = {k: i}
    m.set(k, i + 1)
    print(m.get(k, i))
    let b: array[int64, 2] = ![i, 1]
    b.set(1, i)
    print(b.get(1))
    let s: set[int64] = {4}
    print(s.contains(i))
""",
            "[4, 1, 4]\n5\n4\ntrue\n",
            id="collection_elements",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 4
    let w: int64 = 9
    let t: int64 = len('a') == 1 ? i : w
    print(t)
    let m: int64 = match i:
        4 => i
        _ => w
    print(m)
""",
            "4\n4\n",
            id="branches",
        ),
        pytest.param(
            """fn f(v: complex) -> complex:
    return v

fn g(v: int32) -> complex:
    return v

fn main() -> None:
    let i: int32 = 4
    print(f(i + 1))
    print(g(i))
    print(f(float64(2.0)))
""",
            "5+0i\n4+0i\n2+0i\n",
            id="complex_results",
        ),
        pytest.param(
            """record P:
    z: complex

class Q:
    pub z: complex
    fn new(z: complex):
        self.z = z

fn f(z: complex) -> complex:
    return z

fn g(n: int32) -> complex:
    return n

fn main() -> None:
    let i: int32 = 4
    let c: complex = i
    print(c)
    print(f(5))
    print(g(6))
    c := 7
    print(c)
    c := i
    let p = P {z: i}
    print(p.z)
    let q = Q(i)
    q.z := 9
    print(q.z)
    let h = lambda n: int32 -> complex => n
    let r = h(3)
    print(r)
    let k = lambda n: complex -> complex => n
    let s = k(c)
    print(s)
    let t = lambda n: complex -> complex => n + n
    print(t(s))
    print(c)
""",
            "4+0i\n5+0i\n6+0i\n7+0i\n4+0i\n9+0i\n3+0i\n4+0i\n8+0i\n4+0i\n",
            id="complex_positions",
        ),
        pytest.param(
            """fn f(z: complex) -> complex:
    return z

fn main() -> None:
    let i: int32 = 4
    let c: complex = 0
    let o: Option[complex] = i
    for n in 0..300000:
        c := f(i) + 1
        o := i
    print(c)
""",
            "5+0i\n",
            id="complex_loop",
        ),
        pytest.param(
            """record P:
    x: float64

fn f(x: float32, y: float64) -> float64:
    return y

fn back() -> float64:
    return 10000000000000000000

fn main() -> None:
    let a: float32 = 3000000000
    print(a)
    print(f(3000000000, -10000000000000000000))
    print(back())
    let p = P {x: 10000000000000000000}
    print(p.x)
    let b: float64 = len('a') == 1 ? 20000000000000000000 : 1
    print(b)
    b := 5000000000
    print(b)
    let l: list[float64] = [3000000000, 1]
    print(l)
""",
            "3e+09\n-1e+19\n1e+19\n1e+19\n2e+19\n5e+09\n[3e+09, 1]\n",
            id="wide_literals",
        ),
        pytest.param(
            """fn same[T](value: T) -> T:
    return value

fn success() -> Result[float64, string]:
    return Ok(9223372036854775808)

fn failure() -> Result[string, float64]:
    return Err(-9223372036854775809)

fn main() -> None:
    match success():
        Ok(value) => print(value)
        _ => print(0)
    match failure():
        Err(value) => print(value)
        _ => print(0)
    print(same[float64](9223372036854775808))
    let pair: any[float64, float64] = any(9223372036854775808, 1.5)
    print(pair)
""",
            "9.223372036854776e+18\n-9.223372036854776e+18\n9.223372036854776e+18\nany(9.223372036854776e+18, 1.5)\n",
            id="wide_literals_in_calls",
        ),
    ],
)
def test_narrow_numbers_widen_where_a_wider_type_is_expected(tmp_path, source, expected):
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    ("statements", "expected"),
    [
        pytest.param("let v: int64 = -5\nprint(v)", "-5", id="negative"),
        pytest.param("let v: int64 = -9223372036854775808\nprint(v)", "-9223372036854775808", id="int64_minimum"),
        pytest.param("let v: int32 = -2147483648\nprint(v)", "-2147483648", id="int32_minimum"),
        pytest.param("let v: int8 = -128\nprint(v)", "-128", id="int8_minimum"),
        pytest.param("let v: int64 = -(-5000000000)\nprint(v)", "5000000000", id="repeated_sign"),
        pytest.param("let v: float64 = -5000000000\nprint(v == float64(-5000000000.0))", "true", id="float"),
        pytest.param("let v: list[int64] = [-5000000000, 1]\nprint(v)", "[-5000000000, 1]", id="list"),
        pytest.param("let v: int64 = len('a') == 1 ? -5000000000 : 1\nprint(v)", "-5000000000", id="ternary"),
        pytest.param("let v: int64 = 1\nprint(v - 5000000000)", "-4999999999", id="operand"),
        pytest.param("print(int64(-5000000000))", "-5000000000", id="cast"),
        pytest.param("let v: int64 = 86400 * 1000000\nprint(v)", "86400000000", id="constant_expression"),
        pytest.param("const K: int64 = 5\nlet v: int32 = K\nprint(v)", "5", id="narrowed_constant"),
        pytest.param("let v = 5000000000\nprint(v)", "5000000000", id="inferred"),
        pytest.param("print(5000000000)\nprint(-5000000000)", "5000000000\n-5000000000", id="untyped"),
    ],
)
def test_integer_literals_keep_their_value(tmp_path, statements, expected):
    body = "".join(f"    {line}\n" for line in statements.splitlines())
    run_with_asan(tmp_path, f"fn main() -> None:\n{body}", f"{expected}\n")


def test_float_literals_keep_float64_precision(tmp_path) -> None:
    run_with_asan(
        tmp_path,
        """fn half(v: float64) -> float64:
    return v

fn main() -> None:
    let x: float64 = -0.1
    let y: float64 = 0.1
    print(x == -y)
    let product: float64 = 0.1 * 3.0
    let separate: float64 = y * 3.0
    print(product == separate)
    print(half(-0.1) == x)
""",
        "true\ntrue\ntrue\n",
    )
