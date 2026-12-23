"""Where collections convert, for docs/examples/02-intermediate/08d-collection-conversions.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            """fn numbers() -> list[int64]:
    return [3, 4]

fn values(i: int32) -> list[int64]:
    return [i, 4]

fn option(i: int32) -> Option[list[int64]]:
    return [i]

fn texts() -> list[Option[string]]:
    return ['a', None]

fn pairs(i: int32) -> map[string, int64]:
    return {'k': i}

fn unique(i: int32) -> set[int64]:
    return {i, 7}

fn fixed(i: int32) -> array[int64, 2]:
    return ![i, 7]

fn both(i: int32) -> tuple[int64, string]:
    return (i, 'x')

fn main() -> None:
    print(numbers())
    print(values(3))
    print(option(3) ?? [9])
    print(len(texts()))
    print(pairs(3).get('k', 0))
    print(unique(3).contains(3))
    print(fixed(3).get(0))
    let (number, text) = both(5)
    print(number)
    print(text)
""",
            "[3, 4]\n[3, 4]\n[3]\n2\n3\ntrue\n3\n5\nx\n",
            id="returned_literals",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 3
    let wide: list[int64] = [5000000000]
    let missing: Option[list[int64]] = None
    print(missing ?? [i])
    print(i == 3 ? [1, 2] : wide)
    print(i == 3 ? [1, 2] : [5000000000])
    let groups: list[list[int64]] = [wide]
    for group in [...groups, [i]]:
        print(group)
""",
            "[3]\n[1, 2]\n[1, 2]\n[5000000000]\n[3]\n",
            id="literals_beside_wider_values",
        ),
        pytest.param(
            """fn pick(n: int32, values: list[int32]) -> Option[list[int64]]:
    return match n:
        0 => None
        _ => values

fn main() -> None:
    print(pick(1, [4]) ?? [0])
    print(pick(0, [4]) ?? [0])
    let n = 1
    let option: Option[list[int64]] = match n:
        0 => None
        _ => [n]
    print(option ?? [0])
""",
            "[4]\n[0]\n[1]\n",
            id="match_with_a_none_arm",
        ),
        pytest.param(
            """fn first(pair: tuple[int64, string]) -> int64:
    let (number, text) = pair
    return number

fn main() -> None:
    let i: int32 = 5
    let pair = (i, 'a')
    let wide: tuple[int64, string] = pair
    let (number, text) = wide
    print(number)
    print(first(pair))
    let inner = ((i, 2), 'z')
    let nested: tuple[tuple[float64, int32], string] = inner
    let ((x, y), z) = nested
    print(x)
    print(z)
""",
            "5\n5\n5\nz\n",
            id="tuples_of_numbers",
        ),
        pytest.param(
            """fn sum(values: Range[int64]) -> int64:
    let total: int64 = 0
    for value in values:
        total := total + value
    return total

fn main() -> None:
    let start: int32 = 1
    let values = start..4
    print(sum(values))
    print(sum(1..=4))
""",
            "6\n10\n",
            id="ranges",
        ),
        pytest.param(
            """fn load(fails: bool) -> Result[string, list[int32]]:
    if fails:
        return Err([1])
    return Ok('a')

fn forward(fails: bool) -> Result[string, list[int64]]:
    let value = try load(fails)
    return Ok(value)

fn main() -> None:
    let error = match forward(true):
        Err(e) => e.get(0)
        _ => 99
    print(error)
    let value = match forward(false):
        Ok(v) => v
        _ => 'none'
    print(value)
""",
            "1\na\n",
            id="try_error",
        ),
        pytest.param(
            """fn single(values: list[int64]) -> bool:
    return len(values) == 1

fn main() -> None:
    let a: list[int32] = [1]
    let b: list[int32] = [2, 3]
    if single(any(a, b)):
        print('any')
    if single(all(a, b)):
        print('all')
""",
            "any\n",
            id="junction_argument",
        ),
        pytest.param(
            """fn add(number: int64, values: list[int64]) -> int64:
    return number + values.get(0)

fn main() -> None:
    let values: list[int32] = [1]
    let number: int64 = 5
    let total = number |> _ + add(_, values)
    print(total)
""",
            "11\n",
            id="placeholder_pipe",
        ),
        pytest.param(
            """protocol Holder:
    values: list[int64]

class Store:
    pub values: list[int64]
    fn new(values: list[int64]):
        self.values = values

fn fill(target: Holder, values: list[int32]) -> None:
    target.values := values
    return None

fn main() -> None:
    let store = Store([])
    let values: list[int32] = [1, 2]
    fill(store, values)
    print(store.values)
    let wide: list[int64] = []
    let number = 0
    (wide, number) := (values, 4)
    print(wide)
    let either: Union[list[int64], string] = [3, 4]
    either := values
    print(number)
""",
            "[1, 2]\n[1, 2]\n4\n",
            id="protocol_field_and_destructuring",
        ),
        pytest.param(
            """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let functions = [increment]
    let same: list[Callable[int32, int32]] = functions
    same.append(increment)
    print(len(functions))
""",
            "2\n",
            id="callable_names_keep_the_alias",
        ),
    ],
)
def test_every_position_converts_to_the_declared_type(tmp_path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)


def test_wide_literal_takes_the_floating_type_inside_collections(tmp_path) -> None:
    run_with_asan(
        tmp_path,
        """fn first(values: list[float64]) -> float64:
    return values.get(0)

fn sum(left: float64, right: float64) -> float64:
    return left + right

fn main() -> None:
    let missing: Option[float64] = None
    let nested: list[list[float64]] = [[9223372036854775808]]
    let named: map[string, list[float64]] = {'a': [9223372036854775808, 1]}
    let spread: list[float64] = [...[9223372036854775808], 1]
    print(first([9223372036854775808]))
    print(first(...([9223372036854775808],)))
    print(sum(9223372036854775808, ...(-9223372036854775809,)))
    print(missing ?? 9223372036854775808)
    print(first(nested.get(0)))
    print(first(named.get('a', [0.0])))
    print(spread)
""",
        "9.223372036854776e+18\n9.223372036854776e+18\n0\n9.223372036854776e+18\n9.223372036854776e+18\n"
        "9.223372036854776e+18\n[9.223372036854776e+18, 1]\n",
    )


def test_destructuring_assignment_builds_literals_in_the_target_type(tmp_path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let unique: set[float32] = {0.5}
    let named: map[int64, float64] = {}
    let texts: list[Option[string]] = []
    let last = 'x'
    for i in 0..3:
        (texts, last) := ([`q{i}`, None], `w{i}`)
    (unique, (named,)) := ({1}, ({2: 3},))
    print(unique.contains(1.0))
    print(named.get(2, 0.0))
    print(len(texts))
    print(last)
""",
        "true\n3\n2\nw2\n",
    )


def test_module_variable_assignment_converts(tmp_path) -> None:
    (tmp_path / "state.sl").write_text(
        "export let shared: list[int64] = [1]\nexport fn size() -> int64:\n    return len(shared)\n", encoding="utf-8"
    )
    run_with_asan(
        tmp_path,
        """import state

fn main() -> None:
    let values: list[int32] = [7, 8]
    state.shared := values
    values.append(9)
    print(state.size())
    for value in state.shared:
        print(value)
""",
        "2\n7\n8\n",
    )


def test_iterator_converts_each_item_and_shares_the_position(tmp_path) -> None:
    run_with_asan(
        tmp_path,
        """effect Source:
    fn items() -> Iterator[int64]:
        ...

class Animal:
    pub fn legs(self) -> int32:
        return 0

class Dog(Animal):
    override pub fn legs(self) -> int32:
        return 4

fn double(value: int64) -> int64:
    return value * int64(2)

fn first(items: Iterator[float64]) -> Result[float64, PipelineError]:
    for item in items:
        return Ok(item)
    return Ok(0.0)

fn legs(items: Iterator[Animal]) -> Result[int32, PipelineError]:
    for item in items:
        return Ok(item.legs())
    return Ok(0)

fn made() -> Iterator[int64]:
    let values: list[int32] = [-5]
    return iter(values)

fn perform_items() -> Iterator[int64] & {Source}:
    return perform Source.items()

fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [-1, -2, -3, -4]
    let narrow: Iterator[int32] = iter(values)
    let wide: Iterator[int64] = narrow
    let one: Result[Option[int64], PipelineError] = Ok(int64(-1))
    let two: Result[float64, PipelineError] = Ok(-2.0)
    let three: Result[Option[int32], PipelineError] = Ok(int32(-3))
    print(next(wide) == one)
    print(first(narrow) == two)
    print(next(narrow) == three)
    let rest: list[int64] = try wide |> transform(double) |> to_list()
    print(rest)
    let returned: list[int64] = try to_list(made())
    print(returned)
    let resumed: Iterator[int64] = handle perform_items():
        effect Source.items() => resume iter(values)
    print(next(resumed) == one)
    let nested: list[list[int32]] = [[-6]]
    let inner: Iterator[list[int64]] = iter(nested)
    for item in inner:
        print(item)
    let four: Result[int32, PipelineError] = Ok(4)
    let dogs: list[Dog] = [Dog()]
    print(legs(iter(dogs)) == four)
    return Ok(None)
""",
        "true\ntrue\ntrue\n[-8]\n[-5]\ntrue\n[-6]\ntrue\n",
    )


def test_exhaustive_result_match_without_wildcard(tmp_path):
    run_with_asan(
        tmp_path,
        """fn classify(value: Result[int32, string]) -> int32:
    return match value:
        Ok(number) => number
        Err(error) => 0

fn main() -> None:
    let ok: Result[int32, string] = Ok(42)
    let err: Result[int32, string] = Err('error')
    print(classify(ok))
    print(classify(err))
""",
        "42\n0\n",
    )


def test_payloads_convert_into_a_union_wherever_a_value_is_stored(tmp_path: Path) -> None:
    # docs/examples/03-advanced/15f-union-patterns.sl
    run_with_asan(
        tmp_path,
        """class C:
    pub w: Union[int32, string, bool] = 1
    pub o: Option[Union[int32, string, bool]]
    pub r: Result[Union[int32, string], string]
    fn new(r: Result[Union[int32, string], string]):
        self.r = r
fn src() -> Union[int32, string]:
    return `s {1}`
fn res() -> Result[string, string]:
    return Ok(`r {1}`)
fn show(o: Option[Union[int32, string, bool]]) -> string:
    return match o:
        None => 'none'
        n: int32 => `int {n}`
        s: string => `str {s}`
        b: bool => `bool {b}`
fn showr(o: Result[Union[int32, string], string]) -> string:
    return match o:
        Ok(v) => show(v)
        Err(e) => e
fn wide(u: Union[int32, string]) -> Option[Union[int32, string, bool]]:
    return u
fn num(o: Option[int32]) -> Option[Union[int64, string]]:
    return o
let top: Option[string] = `top {1}`
let topu: Option[Union[int32, string, bool]] = top
fn main() -> None:
    let u = src()
    let a: Option[Union[int32, string, bool]] = u
    print(show(a))
    print(show(u))
    print(show(wide(u)))
    print(show(topu))
    topu := u
    print(show(topu))
    let r = res()
    let c = C(r)
    print(showr(c.r))
    c.r := res()
    print(showr(c.r))
    print(showr(r))
    c.w := u
    print(show(c.w))
    c.o := u
    print(show(c.o))
    let ou: Option[Union[int32, string]] = u
    c.o := ou
    print(show(c.o))
    let l: list[Union[int32, string]] = [u, 1]
    let l2: list[Union[int32, string, bool]] = l
    for x in l2:
        print(show(x))
    let t: tuple[Union[int32, string], int32] = (u, 1)
    let t2: tuple[Union[int32, string, bool], int64] = t
    let (x1, x2) = t2
    print(show(x1))
    print(num(3) is None)
""",
        "str s 1\nstr s 1\nstr s 1\nstr top 1\nstr s 1\nstr r 1\nstr r 1\nstr r 1\n"
        "str s 1\nstr s 1\nstr s 1\nstr s 1\nint 1\nstr s 1\nfalse\n",
    )


def test_wrapped_payloads_convert_into_a_union(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Named:
    name: string

fn generic[T](value: Option[T]) -> Option[Union[T, string]]:
    return value

fn show(value: Option[Union[int32, string]]) -> string:
    return match value:
        None => 'none'
        n: int32 => `int {n}`
        s: string => `str {s}`

async fn load() -> Option[string]:
    return `later {1}`

async fn main() -> None:
    let number: Option[int32] = 2
    let text: Option[string] = `s {1}`
    let empty: Option[string] = None
    print(show(generic(number)))
    print(show(empty))
    let got: Option[Union[int32, string]] = await load()
    print(show(got))
    let values = [text, empty]
    let wide: list[Option[Union[int32, string]]] = values
    for value in wide:
        print(show(value))
    let nested: Option[Option[string]] = text
    let nested_wide: Option[Option[Union[int32, string]]] = nested
    print(nested_wide is None)
    let real: Option[float64] = 1.5
    let either: Option[Union[float64, string]] = real
    print(either is None)
    let named: Option[Named] = Named { name: `n {1}` }
    let named_wide: Option[Union[Named, int32]] = named
    print(named_wide is None)
    let point: Option[complex] = 1i
    let point_wide: Option[Union[complex, string]] = point
    print(point_wide is None)
""",
        "int 2\nnone\nstr later 1\nstr s 1\nnone\nfalse\nfalse\nfalse\nfalse\n",
    )
