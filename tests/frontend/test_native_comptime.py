"""Check native compile-time evaluation, emitted values and error boundaries."""

import json
import os
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_comptime_embeds_maps_with_enum_and_record_values(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """enum Rule:
    Every
    Port { number: int32 }

record Route:
    name: string
    rules: list[Rule]

fn read_routes(text: string) -> map[string, Route]:
    let routes: map[string, Route] = {}
    for word in text.split(';'):
        let parts = word.split('=')
        let rules = [Rule.Every]
        if parts.get(1) != '*':
            rules := [Rule.Port { number: int32(parts.get(1)) }]
        routes.set(parts.get(0), Route { name: parts.get(0), rules: rules })
    return routes

fn port(rule: Rule) -> int32:
    return match rule:
        Rule.Every => 0
        Rule.Port { number } => number

const ROUTES = comptime read_routes('web=8080;all=*;web=443')

fn main() -> None:
    let missing = Route { name: 'missing', rules: [Rule.Port { number: 99 }] }
    print(len(ROUTES))
    print(port(ROUTES.get('web', missing).rules.get(0)))
    print(port(ROUTES.get('all', missing).rules.get(0)))
    print(port(missing.rules.get(0)))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2\n443\n0\n99\n", "")


@pytest.mark.e2e
def test_native_comptime_binds_tuple_sizes_and_embeds_options(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn size() -> tuple[int32, int32]:
    return (3, 2)

fn find(key: string) -> Option[int32]:
    return {'present': 4}.get(key)

const (WIDTH, HEIGHT) = comptime size()
const MISSING = comptime find('absent')
const PRESENT = comptime find('present')

fn main() -> None:
    let row: array[int32, WIDTH] = ![HEIGHT, HEIGHT, HEIGHT]
    print(row)
    print(MISSING ?? 5)
    print(PRESENT ?? 6)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "[2, 2, 2]\n5\n4\n", "")


@pytest.mark.e2e
def test_native_comptime_preserves_collection_snapshots(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """record Packet:
    sequence: list[int32]

fn captured() -> tuple[Packet, list[list[int32]], map[string, list[int32]]]:
    let sequence = [1]
    let packet = Packet { sequence: sequence }
    let rows = [sequence]
    let table = {'before': sequence}
    sequence.append(2)
    table.set('after', sequence)
    return (packet, rows, table)

fn main() -> None:
    let (packet, rows, table) = comptime captured()
    print(packet.sequence)
    print(rows)
    print(table)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "[1]\n[[1]]\n{before: [1], after: [1, 2]}\n", "")


@pytest.mark.e2e
def test_native_comptime_folds_calls_and_sizes_arrays(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """pure fn power(base: int64, exponent: int64) -> int64:
    return exponent == 0 ? 1 : base * power(base, exponent - 1)

const SIZE = comptime power(2, 3)

fn main() -> None:
    const exponent = 2
    let values: array[int32, SIZE] = ![1, 2, 3, 4, 5, 6, 7, 8]
    print(len(values))
    print(comptime power(10, exponent))
    print(comptime (3 > 2))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "8\n100\ntrue\n", "")


@pytest.mark.parametrize(
    ("source", "code", "message"),
    [
        ("fn main():\n    let n = 3\n    print(comptime (n + 1))\n", "E0405", "known at compile time"),
        ("const RESULT = comptime (2 // 0)\n", "E0380", "Division by zero"),
        (
            "fn divide(divisor: int32) -> int32:\n    return 2 // divisor\nconst RESULT = comptime divide(0)\n",
            "E0408",
            "division by zero",
        ),
        ("const RESULT = comptime (2147483647 + 1)\n", "E0408", "integer overflow"),
        (
            "fn count() -> int64:\n    print('effect')\n    return 1\nconst RESULT = comptime count()\n",
            "E0406",
            "effect",
        ),
        (
            """fn value() -> Result[int32, string]:
    return Ok(7)

const WRAPPED = comptime [value()]
""",
            "E0407",
            "a `comptime` value cannot have the type list[Result[int32, string]]",
        ),
        (
            """fn noisy() -> int32:
    print('effect')
    return 0

fn choose(value: bool) -> int32:
    return match value:
        true => noisy()
        false => 1

const SELECTED = comptime choose(true)
""",
            "E0406",
            "effect",
        ),
        (
            "fn loop_forever() -> int64:\n    return loop_forever()\nconst RESULT = comptime loop_forever()\n",
            "E0409",
            "limit",
        ),
    ],
)
def test_native_comptime_rejects_unavailable_effectful_and_unbounded_values(
    native_codegen: Path, tmp_path: Path, source: str, code: str, message: str
) -> None:
    target = tmp_path / "main.sl"
    target.write_text(source, encoding="utf-8")
    checked = subprocess.run(
        [native_codegen, "check", "--format=json", target],
        cwd=tmp_path,
        env={**os.environ, "PATH": ""},
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    if code in {"E0408", "E0409"}:
        assert diagnostics == []  # No build has primed the evaluator.
    else:
        assert [(entry["code"], entry["stage"]) for entry in diagnostics] == [(code, "analyzer")]
        assert message in diagnostics[0]["message"]
    assert list(tmp_path.iterdir()) == [target]

    # A build must report evaluation failures even if an editor check
    # has no cached values. Neither the linker nor Python is available.
    built = subprocess.run(
        [native_codegen, "build", "--build-dir", tmp_path / "out", target],
        cwd=tmp_path,
        env={**os.environ, "PATH": ""},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert built.returncode == 1, built.stderr
    assert f"error[{code}]" in built.stderr
    assert message in built.stderr
    assert not (tmp_path / "out" / "main").exists()


@pytest.mark.e2e
def test_native_comptime_executes_local_assignments_and_ranges(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn tally(limit: int32) -> int32:
    let total = 0
    for value in 1..=limit:
        if value == 3:
            continue
        if value == 7:
            break
        total += value
    let remaining = 2
    loop remaining > 0:
        total += remaining
        remaining -= 1
    return total

fn descending() -> int32:
    let total = 0
    for value in 4..=2:
        total += value
    return total

const TOTAL = comptime tally(12)
const DOWN = comptime descending()

fn main() -> None:
    print(TOTAL)
    print(DOWN)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "21\n9\n", "")


@pytest.mark.e2e
def test_native_comptime_emits_rounded_float32_and_float64(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn fraction(numerator: float64, denominator: float64) -> float64:
    return numerator / denominator

const WIDE = comptime fraction(1.0, 3.0)
const NARROW = comptime (1.0 / 3.0)

fn main() -> None:
    print(WIDE)
    print(float64(NARROW))
    print(comptime int64(float64(-3.75)))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "0.3333333333333333\n0.3333333432674408\n-3\n",
        "",
    )


@pytest.mark.e2e
def test_native_comptime_embeds_nested_collections_and_fresh_list_values(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn data() -> tuple[list[string], array[int32, 2]]:
    return (['á', 'other'], ![3, 4])

fn count() -> int32:
    let fresh = comptime [1, 2]
    fresh.append(3)
    return int32(len(fresh))

const WORD = comptime `sample {2 + 3}`

fn main() -> None:
    let (labels, values) = comptime data()
    print(labels.get(0))
    print(values.get(1))
    print(WORD)
    print(count())
    print(count())
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "á\n4\nsample 5\n3\n3\n", "")


@pytest.mark.e2e
def test_native_comptime_builds_tables_and_text_using_std_math(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """import std.numbers.math as maths

fn table() -> array[float64, 3]:
    const step = maths.PI / 8.0
    return ![maths.sin(0.0), maths.sin(step), maths.sin(step * 2.0)]

fn primes(limit: int32) -> string:
    let found: list[string] = []
    for number in 2..limit:
        let divisor = 2
        loop divisor * divisor <= number and number % divisor != 0:
            divisor += 1
        if divisor * divisor > number:
            found.append(`{number}`)
    return ' '.join(found)

const SINES = comptime table()
const PRIMES = comptime primes(13)

fn main() -> None:
    print(SINES.get(0))
    print(SINES.get(1))
    print(SINES.get(2))
    print(PRIMES)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "0\n0.3826834323650898\n0.7071067811865475\n2 3 5 7 11\n",
        "",
    )


@pytest.mark.e2e
def test_native_comptime_matches_results_and_evaluates_only_the_selected_arm(
    native_codegen: Path, tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn choose(valid: bool) -> Result[int32, string]:
    if valid:
        return Ok(7)
    return Err('invalid')

fn fail() -> int32:
    assert false
    return 0

fn examine(valid: bool) -> int32:
    let outer = 12
    let selected = match choose(valid):
        Ok(outer) if outer == 0 => fail()
        Ok(outer) if outer > 0 => outer
        Err('invalid') => 3
        _ => fail()
    return outer + selected

fn optional(value: bool) -> int32:
    let choice: Option[int32] = value ? 2 : None
    return match choice:
        number: int32 => number
        None => 5

const FIRST = comptime examine(true)
const SECOND = comptime examine(false)
const PRESENT = comptime optional(true)
const ABSENT = comptime optional(false)

fn main() -> None:
    print(FIRST)
    print(SECOND)
    print(PRESENT)
    print(ABSENT)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "19\n15\n2\n5\n", "")


@pytest.mark.e2e
def test_native_comptime_matches_nested_enum_and_list_patterns(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Packet:
    Empty
    Data { values: list[int32] }

fn score(packet: Packet) -> int64:
    return match packet:
        Packet.Data { values: [1 or 2, 3..=5 as second, ...rest] } => int64(second) + len(rest)
        Packet.Data { ..._ } => -1
        Packet.Empty => 0

fn candidate(value: bool) -> Option[Packet]:
    return value ? Packet.Empty : None

const VALUE = comptime score(Packet.Data { values: [2, 4, 8, 9] })
const PACKET = comptime (match candidate(true):
    Packet.Empty => 10
    None => 20
    _ => 30)
const MISSING_PACKET = comptime (match candidate(false):
    Packet.Empty => 10
    None => 20
    _ => 30)

fn main() -> None:
    print(VALUE)
    print(PACKET)
    print(MISSING_PACKET)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "6\n10\n20\n", "")


@pytest.mark.e2e
def test_native_comptime_embeds_tagged_json_payloads(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.formats.json import Json

fn document() -> map[string, Json]:
    return {'payload': [int64(42), 'text', None]}

const DOCUMENT = comptime document()

fn main() -> None:
    let payload = DOCUMENT.get('payload')
    if payload is list[Json]:
        let number = payload.get(0)
        let text = payload.get(1)
        if number is int64 and text is string:
            print(number)
            print(text)
        print(payload.get(2) is None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\ntext\ntrue\n", "")


@pytest.mark.e2e
def test_comptime_applies_imported_argument_defaults_in_order(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "numbers.sl").write_text(
        """module numbers

const offset: int32 = 10

export pure fn total(base: int32, next: int32 = base + offset, final: int32 = next + 1) -> int32:
    return final
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """import numbers

fn main() -> None:
    const offset: int32 = 200
    print(offset)
    print(comptime numbers.total(3))
    print(comptime numbers.total(3, 22))
    print(comptime numbers.total(3, 22, 5))
    print(comptime numbers.total(next=6, base=3))
    print(comptime numbers.total(3, final=8))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "200\n14\n23\n5\n7\n8\n", "")


@pytest.mark.e2e
def test_native_comptime_propagates_try_and_applies_record_defaults(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Fault:
    message: string
    exit_code: int32 = 17

fn read(available: bool) -> Result[int32, Fault]:
    return available ? Ok(40) : Err(Fault { message: 'missing' })

fn expected(available: bool) -> Result[int32, Fault]:
    let value = try read(available)
    return Ok(value + 2)

fn code(available: bool) -> int32:
    return match expected(available):
        Ok(value) => value
        Err(problem) => problem.exit_code

const GOOD = comptime code(true)
const BAD = comptime code(false)

fn main() -> None:
    print(GOOD)
    print(BAD)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\n17\n", "")


@pytest.mark.e2e
def test_native_comptime_narrows_json_numbers_by_their_discriminator(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.formats.json import Json

fn classify(value: Json) -> int64:
    if value is int64 and value < 100:
        return value + 1
    return value is float64 ? int64(value * 2.0) : -1

const INTEGER = comptime classify(42)
const REAL = comptime classify(12.5)
const ABSENT = comptime classify(None)

fn main() -> None:
    print(INTEGER)
    print(REAL)
    print(ABSENT)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "43\n25\n-1\n", "")


@pytest.mark.e2e
def test_native_comptime_text_methods(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """const NAME: string = comptime(' Content-Type '.trim().lower().pad_end(14, '.'))
const PRICE: string = comptime((2.5).to_string(decimals=2).pad_start(6, '0'))
const LABEL: string = comptime('éx'.repeat(3).slice(1, 4).upper())
fn main() -> None:
    print(`{NAME}{PRICE} {LABEL}`)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "content-type..002.50 XÉX\n", "")


@pytest.mark.e2e
def test_native_comptime_unpack_and_swap(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Point:
    x: int32
    y: int32
fn compute() -> int32:
    let Point { x, y: vertical } = Point { x: 2, y: 7 }
    let (first, ...rest) = (x, vertical, 5)
    let (second, third) = rest
    (first, second) := (second, first)
    return first * 100 + second * 10 + third
const VALUE = comptime compute()
fn main() -> None:
    print(VALUE)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "725\n", "")


@pytest.mark.e2e
def test_native_comptime_aggregate_refinements(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Port = int32 where value > 0
record Route:
    port: Port
fn make() -> array[Port, 2]:
    return ![Port(4), Port(5)]
fn route() -> Route:
    return Route { port: 80 }
const PORTS = comptime make()
const ROUTE = comptime route()
fn main() -> None:
    print(PORTS.get(1))
    print(ROUTE.port)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "5\n80\n", "")


@pytest.mark.e2e
def test_native_comptime_concrete_variant_result(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Val[T]:
    P { a: int64 } -> Val[int64]
    L { a: list[T] } -> Val[list[T]]
fn f() -> int64:
    let v = Val.P { a: 4 }
    return match v:
        P { a: n } => n
const T = comptime f()

fn main() -> None:
    print(T)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "4\n", "")


@pytest.mark.e2e
def test_native_comptime_signature_and_local_lengths(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn twice(n: int32) -> int32:
    return n * 2
const N = comptime twice(2)
fn first(a: array[int32, N]) -> int32:
    return a.get(0)
fn main() -> None:
    let a: array[int32, comptime twice(2)] = ![1, 2, 3, 4]
    print(first(a))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n", "")


@pytest.mark.e2e
def test_native_comptime_reads_scalar_and_tuple_constants(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """const (N, M) = (int64(4), 1)
const LABEL = 'name'
fn render() -> string:
    return `{LABEL}:{N}`
const TEXT = comptime render()
fn main() -> None:
    print(TEXT)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "name:4\n", "")


@pytest.mark.e2e
def test_native_comptime_embeds_refined_elements_as_storage(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Port = int32 where value > 0
fn ports() -> array[Port, 2]:
    return ![Port(4), Port(5)]
const VALUES: array[int32, 2] = comptime ports()
fn main() -> None:
    print(VALUES.get(0) + VALUES.get(1))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "9\n", "")


@pytest.mark.e2e
def test_native_comptime_reuses_scalar_tail_frame(native_codegen: Path, tmp_path: Path) -> None:
    from tests.codegen.test_tail_recursion import DEEP_RECURSION

    (tmp_path / "main.sl").write_text(DEEP_RECURSION, encoding="utf-8")
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "500000\n", "")
