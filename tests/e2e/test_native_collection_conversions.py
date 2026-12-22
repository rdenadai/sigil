"""Implicit conversions for docs/examples/02-intermediate/08d-collection-conversions.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]

SHOW = """fn show(xs: list[int64]) -> int32:
    for x in xs:
        print(x)
    return 0

"""


def test_converted_list_has_its_own_storage(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let small: list[int32] = [3, 4]
    let wide: list[int64] = small
    small.append(5)
    wide.append(6)
    print(wide)
    print(small)
    let same: list[int32] = small
    same.append(7)
    print(small)
""",
        "[3, 4, 6]\n[3, 4, 5]\n[3, 4, 5, 7]\n",
    )


@pytest.mark.parametrize(
    ("source", "expected", "input_data"),
    [
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let b: list[int64] = [1]
    b := a
    a.append(5)
    print(show(b))
""",
            "3\n4\n0\n",
            None,
            id="reassignment",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let b: list[list[int64]] = []
    b.append(a)
    for x in b:
        print(show(x))
""",
            "3\n4\n0\n",
            None,
            id="list_append",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: array[int32, 2] = ![3, 4]
    let b: array[int64, 2] = a
    print(b.get(0))
    print(b.get(1))
""",
            "3\n4\n",
            None,
            id="array",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: set[int32] = {{3}}
    let b: set[int64] = a
    for x in b:
        print(x)
""",
            "3\n",
            None,
            id="set",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: map[string, int32] = {{'k': 3}}
    let b: map[string, int64] = a
    let k = 'k'
    print(b.get(k, 9))
""",
            "3\n",
            None,
            id="map_value",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let b: list[float64] = a
    for x in b:
        print(x == float64(3.0))
""",
            "true\nfalse\n",
            None,
            id="integer_to_float",
        ),
        pytest.param(
            f"""{SHOW}class Box:
    pub xs: list[int64]
    fn new(xs: list[int64]):
        self.xs = xs

    pub fn put(self, xs: list[int64]) -> int32:
        self.xs := xs
        return 1

fn main() -> None:
    let a: list[int32] = [3, 4]
    let b = Box(a)
    print(show(b.xs))
    let z: list[int32] = [8]
    print(b.put(z))
    print(show(b.xs))
    b.xs := a
    print(show(b.xs))
""",
            "3\n4\n0\n1\n8\n0\n3\n4\n0\n",
            None,
            id="class_field",
        ),
        pytest.param(
            f"""{SHOW}fn make() -> list[int32]:
    return [7]

class Box:
    pub xs: list[int64] = make()
    pub n: int32
    fn new(n: int32):
        self.n = n

fn main() -> None:
    let b = Box(1)
    print(show(b.xs))
""",
            "7\n0\n",
            None,
            id="class_field_default",
        ),
        pytest.param(
            f"""{SHOW}fn base() -> list[int32]:
    return [5]

fn f(xs: list[int64] = base()) -> int32:
    return show(xs)

fn main() -> None:
    print(f())
""",
            "5\n0\n",
            None,
            id="parameter_default",
        ),
        pytest.param(
            f"""{SHOW}fn f(n: int32, xs: list[int64]) -> int32:
    print(n)
    return show(xs)

fn main() -> None:
    let a: list[int32] = [3, 4]
    print(f(xs=a, n=1))
""",
            "1\n3\n4\n0\n",
            None,
            id="named_argument",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let d: list[int64] = [9]
    let t = len(a) > 1
    let b = (t ? a : d)
    print(show(b))
    let e: list[int64] = (t ? a : a)
    print(show(e))
""",
            "3\n4\n0\n3\n4\n0\n",
            None,
            id="ternary",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let d: list[int64] = [9]
    let b = match len(a):
        2 => a
        _ => d
    print(show(b))
    let e: list[int64] = match len(a):
        2 => a
        _ => a
    print(show(e))
""",
            "3\n4\n0\n3\n4\n0\n",
            None,
            id="match_arm",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let d: list[int64] = [9]
    for x in [a, d]:
        print(show(x))
""",
            "3\n4\n0\n9\n0\n",
            None,
            id="list_literal_elements",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let f: Callable[list[int64], int32] = show
    print(f(a))
""",
            "3\n4\n0\n",
            None,
            id="callable_value",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let f = lambda n: int32 -> list[int64] => [n]
    print(show(f(2)))
    let g = lambda xs: list[int32] -> list[int64] => xs
    print(show(g(a)))
""",
            "2\n0\n3\n4\n0\n",
            None,
            id="lambda_result",
        ),
        pytest.param(
            f"""{SHOW}let base: list[int32] = [3, 4]
let wide: list[int64] = base

fn main() -> None:
    base.append(5)
    print(show(wide))
""",
            "3\n4\n0\n",
            None,
            id="module_variable",
        ),
        pytest.param(
            f"""{SHOW}fn f(a: list[int32]) -> Result[list[int64], string]:
    if len(a) == 0:
        return Err('e')
    return Ok(a)

fn g(r: Result[list[int32], string]) -> Result[list[int64], string]:
    return r

fn main() -> None:
    let a: list[int32] = [3, 4]
    match f(a):
        Ok(v) => print(show(v))
        _ => print('err')
    match g(Ok(a)):
        Ok(v) => print(show(v))
        _ => print('err')
""",
            "3\n4\n0\n3\n4\n0\n",
            None,
            id="result_payload",
        ),
        pytest.param(
            f"""{SHOW}fn f() -> Result[list[int32], string]:
    return Ok([3])

fn g() -> Result[int32, string]:
    let b: list[int64] = try f()
    return Ok(show(b))

fn main() -> None:
    match g():
        Ok(v) => print(v)
        _ => print('err')
""",
            "3\n0\n",
            None,
            id="try_payload",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let t: tuple[list[int32], int32] = (a, 1)
    let u: tuple[list[int64], int64] = t
    let (x, y) = u
    print(show(x))
    print(y)
""",
            "3\n4\n0\n1\n",
            None,
            id="tuple_elements",
        ),
        pytest.param(
            f"""{SHOW}record Inner[T]:
    v: T

fn first[T](xs: list[T]) -> list[T]:
    return xs

fn main() -> None:
    let a: list[int32] = [3, 4]
    let r: Inner[list[int32]] = Inner {{v: a}}
    let s: Inner[list[int64]] = r
    print(show(s.v))
    print(show(first[int64](a)))
""",
            "3\n4\n0\n3\n4\n0\n",
            None,
            id="generic_record",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let u: Union[list[int64], string] = a
    match u:
        _ => print('ok')
""",
            "ok\n",
            None,
            id="union_member",
        ),
        pytest.param(
            f"""{SHOW}fn opt(xs: list[Option[string]]) -> int32:
    for x in xs:
        print(x ?? 'none')
    return 0

fn main() -> None:
    let s: string = input()
    let a: list[string] = [s, 'b']
    print(opt(a))
    print(len(a))
""",
            "owned\nb\n0\n2\n",
            "owned\n",
            id="option_elements",
        ),
        pytest.param(
            f"""{SHOW}class Animal:
    pub n: int32
    fn new(n: int32):
        self.n = n

    fn name(self) -> string:
        return 'animal'

class Dog(Animal):
    fn new(n: int32):
        super(n=n)

    override fn name(self) -> string:
        return 'dog'

fn every(xs: list[Animal]) -> int32:
    for x in xs:
        print(x.name())
    return int32(len(xs))

fn main() -> None:
    let a: list[Dog] = [Dog(1), Dog(2)]
    print(every(a))
    let b: list[Animal] = a
    b.append(Animal(3))
    print(every(b))
    print(len(a))
""",
            "dog\ndog\n2\ndog\ndog\nanimal\n3\n2\n",
            None,
            id="class_elements",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    print(len([a, a]))
    show(a)
""",
            "2\n3\n4\n",
            None,
            id="discarded_literal",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    for i in 0..3:
        let b: list[int64] = a
        if i == 1:
            continue
        b.append(i)
        print(len(b))
    print(len(a))
""",
            "3\n3\n2\n",
            None,
            id="loop_body",
        ),
        pytest.param(
            f"""{SHOW}fn main() -> None:
    let a: list[int32] = [3, 4]
    let k = 'k'
    let m: map[string, list[int64]] = {{k: a}}
    let n: map[string, list[int32]] = {{k: a}}
    let w: map[string, list[int64]] = n
    let d: list[int64] = [9]
    print(show(m.get(k, d)))
    print(show(w.get(k, a)))
    m.set(k, a)
    print(len(m))
""",
            "3\n4\n0\n3\n4\n0\n1\n",
            None,
            id="map_of_lists",
        ),
        pytest.param(
            """record Inner[T]:
    v: T
    s: list[T]

fn main() -> None:
    let i: int32 = 3
    let a: Inner[int32] = Inner {v: i, s: [i]}
    let c = [a, a]
    let d: list[Inner[int64]] = c
    c.append(a)
    for x in d:
        print(x.v)
        print(x.s)
    let m: map[int32, Inner[int32]] = {i: a}
    let n: map[int64, Inner[int64]] = m
    print(len(n))
""",
            "3\n[3]\n3\n[3]\n1\n",
            None,
            id="generic_record_elements",
        ),
        pytest.param(
            """record Inner[T]:
    v: T

fn main() -> None:
    let i: int32 = 3
    let a: Inner[int32] = Inner {v: i}
    let b: Inner[complex] = a
    print(b.v)
    let c = [a, a]
    let d: list[Inner[int64]] = c
    for x in d:
        print(x.v)
""",
            "3+0i\n3\n3\n",
            None,
            id="generic_record_to_complex",
        ),
        pytest.param(
            f"""{SHOW}fn f(a: list[int32]) -> list[int64]:
    try:
        return a
    finally:
        let b: list[int64] = a
        print(show(b))

fn main() -> None:
    let a: list[int32] = [3]
    print(show(f(a)))
    let t = len(a) == 1 and show(a) == 0
    print(t)
""",
            "3\n0\n3\n0\n3\ntrue\n",
            None,
            id="return_through_finally",
        ),
        pytest.param(
            f"""{SHOW}fn pick(o: Option[list[int32]], u: Option[list[int32]]) -> int32:
    let w: Option[list[int64]] = o
    let d: list[int64] = [9]
    print(show(w ?? d))
    let z: Option[list[int64]] = u
    print(show(z ?? d))
    return 0

fn main() -> None:
    let a: list[int32] = [3]
    print(pick(a, None))
""",
            "3\n0\n9\n0\n0\n",
            None,
            id="option_payload",
        ),
    ],
)
def test_containers_convert_where_a_wider_type_is_expected(tmp_path, source, expected, input_data):
    run_with_asan(tmp_path, source, expected, input_data=input_data)


@pytest.mark.parametrize(
    ("source", "expected", "input_data"),
    [
        pytest.param(
            """fn main() -> None:
    let i: int32 = 2
    let w: int64 = 5
    let a: list[float64] = [1, -2, i]
    let b: list[int64] = [-1, i + 1, i, w]
    let c = [i, w]
    let d: set[int64] = {i, 3}
    for x in b:
        print(x)
    print(len(a) + len(c) + len(d))
""",
            "-1\n3\n2\n5\n7\n",
            None,
            id="list_and_set_literals",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 2
    let w: int64 = 5
    let o: Option[int32] = i
    let a: list[Option[int64]] = [i, None, o, 7]
    for x in a:
        print(x ?? 9)
""",
            "2\n9\n2\n7\n",
            None,
            id="option_elements",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 2
    let w: int64 = 5
    let t: tuple[int64, float64] = (i, i)
    let (a, b) = t
    print(a)
    print(b == float64(2.0))
""",
            "2\ntrue\n",
            None,
            id="tuple_elements",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 2
    let w: int64 = 5
    let a: array[int64, 2] = ![i, w]
    a.set(1, i)
    print(a.get(0))
    print(a.get(1))
    print(a.contains(i))
""",
            "2\n2\ntrue\n",
            None,
            id="array_operations",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 2
    let w: int64 = 5
    let a: set[int64] = {2, 3}
    print(a.contains(i))
""",
            "true\n",
            None,
            id="set_contains",
        ),
        pytest.param(
            """fn main() -> None:
    let b = byte(200)
    let a: list[int64] = [b]
    for x in a:
        print(x)
""",
            "200\n",
            None,
            id="unsigned_byte",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 2
    let w: int64 = 5
    let a: list[list[int64]] = [[i], [w]]
    let m: map[string, list[int64]] = {'a': [i]}
    for x in a:
        for y in x:
            print(y)
    print(len(m))
""",
            "2\n5\n1\n",
            None,
            id="nested_literals",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 2
    let f = lambda n: int32 -> int64 => n
    print(f(i))
""",
            "2\n",
            None,
            id="lambda_result",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 2
    let key = 'a'
    let values: map[string, int64] = {key: i}
    let missing = 'b'
    print(values.get(missing, i))
    values.set(missing, i)
    print(len(values))
""",
            "2\n2\n",
            None,
            id="map_operations",
        ),
    ],
)
def test_scalar_elements_widen_to_the_container_type(tmp_path, source, expected, input_data):
    run_with_asan(tmp_path, source, expected, input_data=input_data)
