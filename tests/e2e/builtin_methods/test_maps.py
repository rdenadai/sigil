"""Map methods, for docs/examples/02-intermediate/08g-map-methods.sl."""

import pytest

from tests.e2e.builtin_methods.programs import iterating_program, main_program
from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


@pytest.mark.parametrize(
    ("value", "make"),
    [
        pytest.param("string", "text({})", id="string"),
        pytest.param("Entry", "entry({})", id="record"),
        pytest.param("Node", "Node(text({}))", id="class"),
        pytest.param("list[string]", "[text({})]", id="list"),
        pytest.param("set[string]", "{{text({})}}", id="set"),
        pytest.param("tuple[string, int32]", "(text({}), 1)", id="tuple"),
        pytest.param("bool", "{} > 1", id="scalar"),
    ],
)
def test_methods_own_each_value_once(tmp_path, value: str, make: str) -> None:
    one, two, three = (make.format(n) for n in (1, 2, 3))
    run_asan(
        tmp_path,
        main_program(
            f"let entries: map[string, {value}] = {{text(1): {one}, text(2): {two}, text(3): {three}}}",
            "entries.remove(text(1))",
            f"let removed = entries.remove(text(2)) ?? {three}",
            f"let absent = entries.remove(key=text(2)) ?? {three}",
            "entries.set(text(4), removed)",
            "let values = entries.values()",
            "values.append(absent)",
            "let last = values.get(0)",
            "print(entries.contains(text(4)))",
            "print(entries.contains(text(1)))",
            "print(entries.keys())",
            "entries.clear()",
            "print(entries.len())",
            "print(values.len())",
            "entries.set(text(5), last)",
            "print(entries.keys())",
        ),
        "true\nfalse\n[t3, t4]\n0\n3\n[t5]\n",
    )


@pytest.mark.parametrize(
    ("key", "make"),
    [
        pytest.param("string", "text({})", id="string"),
        pytest.param("Entry", "entry({})", id="record"),
        pytest.param("tuple[string, int32]", "(text({}), 1)", id="tuple"),
        pytest.param("int32", "{}", id="scalar"),
    ],
)
def test_methods_own_each_key_once(tmp_path, key: str, make: str) -> None:
    one, two, three = (make.format(n) for n in (1, 2, 3))
    run_asan(
        tmp_path,
        main_program(
            f"let entries: map[{key}, string] = {{{one}: 'a', {two}: 'b'}}",
            f"let kept = {three}",
            "entries.set(kept, 'c')",
            f"print(entries.remove({one}) ?? 'none')",
            f"print(entries.remove({one}) ?? 'none')",
            "print(entries.contains(kept))",
            "let keys = entries.keys()",
            "print(entries.remove(keys.get(1)) ?? 'none')",
            "print(entries.contains(kept))",
            "entries.clear()",
            "print(keys.len())",
        ),
        "a\nnone\ntrue\nc\nfalse\n2\n",
    )


def test_changes_keep_insertion_order(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let entries: map[int32, int32] = {}",
            "for i in 0..100:",
            "    entries.set(99 - i, i)",
            "for key in entries.keys():",
            "    if key % 30 != 0:",
            "        entries.remove(key)",
            "entries.set(60, 0)",
            "entries.remove(30)",
            "entries.set(30, 1)",
            "print(entries.keys())",
            "print(entries.values())",
        ),
        "[90, 60, 0, 30]\n[9, 0, 99, 1]\n",
    )


def test_receivers_and_arguments(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let maybe: Option[map[string, string]] = {'a': text(1), 'b': text(2)}",
            "print(maybe?.contains('a') ?? false)",
            "print(maybe?.remove('a') ?? 'none')",
            "print(maybe?.remove('a') ?? 'none')",
            "print(maybe?.keys() ?? [])",
            "print(maybe?.values() ?? [])",
            "maybe?.clear()",
            "print(maybe?.len() ?? -1)",
            "let wide: map[int64, float64] = {1: 2.5}",
            "let small: int32 = 1",
            "print(wide.contains(small))",
            "let pair: tuple[int64] = (1,)",
            "print(wide.remove(...pair) ?? 0.0)",
            "let frozen: tuple[map[string, string], int32] = ({'c': text(3)}, 1)",
            "let (entries, _) = frozen",
            "let keys = entries.keys()",
            "keys.append('d')",
            "print(keys)",
            "print(entries.len())",
        ),
        "true\nt1\nnone\n[b]\n[t2]\n0\ntrue\n2.5\n[c, d]\n1\n",
    )


def test_junction_receivers_distribute_queries(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let first: map[string, string] = {'a': text(1)}",
            "let second: map[string, string] = {text(2): text(3), 'b': text(4)}",
            "let either = any(first, second)",
            "print(either.len())",
            "print(either.contains(text(2)))",
            "let keys = either.keys()",
            "print(keys.get(0))",
            "print(either.values().contains('t3'))",
            "print(first.values())",
        ),
        "any(1, 2)\nany(false, true)\nany('a', 't2')\nany(false, true)\n[t1]\n",
    )


def test_in_tests_keys_and_contains_chooses_keys_or_values(tmp_path) -> None:
    run_asan(
        tmp_path,
        "fn has[K, V](entries: map[K, V], key: K) -> bool:\n    return key in entries\n\n"
        + main_program(
            "let names: map[string, string] = {text(1): text(2), 'b': text(3)}",
            "print(text(1) in names)",
            "print(text(2) in names)",
            "print(text(2) not in names)",
            "print(names.contains(text(2), by=MapPart.Value))",
            "print(names.contains(text(1), MapPart.Value))",
            "print(names.contains(key=text(1), by=MapPart.Key))",
            "let counts: map[int64, int32] = {1: 10, 2: 20}",
            "let small: int32 = 2",
            "print(small in counts)",
            "print(10 in counts)",
            "print(counts.contains(10, by=MapPart.Value))",
            "print(counts.contains(value=1, by=MapPart.Value))",
            "if 'b' in names and not names.contains('b', by=MapPart.Value):",
            "    print('keys only')",
            "let wanted: list[int64] = [3, 1, 2]",
            "for key in wanted:",
            "    if key not in counts:",
            "        print(key)",
            "let found = wanted |> filter(lambda key: int64 -> bool => key in counts) |> to_list()",
            "match found:",
            "    Ok(values) => print(values)",
            "    Err(_) => print('error')",
            "print(has(names, 'b'))",
            "let maybe: Option[map[string, string]] = names",
            "print(maybe?.contains(text(3), by=MapPart.Value) ?? false)",
            "let either = any(names, {'c': text(4)})",
            "print(either.contains(text(4), by=MapPart.Value))",
        ),
        "true\nfalse\ntrue\ntrue\nfalse\ntrue\ntrue\nfalse\ntrue\nfalse\nkeys only\n3\n[1, 2]\ntrue\ntrue\nany(false, true)\n",
    )


def test_junction_map_selectors_are_not_runtime_arguments(tmp_path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let either = any({'a': 1}, {'b': 2})
    print(either.contains(1, MapPart.Value))
    print(either.contains(value=2, by=MapPart.Value))
    print(either.contains(key='b', by=MapPart.Key))
    print(either.contains(by=MapPart.Value, value=2))
    print(either.contains('a'))
    print(either.get(key='b', fallback=10))
""",
        "any(true, false)\nany(false, true)\nany(false, true)\nany(false, true)\nany(true, false)\nany(10, 2)\n",
    )


@pytest.mark.parametrize("call", ["remove(1)", "remove(2)", "clear()"])
def test_frozen_maps_trap(tmp_path, call: str) -> None:
    result = run_program(
        tmp_path,
        main_program(
            "let frozen: tuple[map[int32, int32], int32] = ({1: 1}, 1)",
            "let (entries, _) = frozen",
            f"entries.{call}",
            "print('unreachable')",
        ),
    )

    assert result.returncode != 0
    assert "unreachable" not in result.stdout


ITERATED = ["let empty: map[int32, int32] = {}", "let entries: map[int32, int32] = {1: 1, 2: 2}"]


@pytest.mark.parametrize("line", ["entries.remove(3)", "entries.keys()", "empty.clear()"])
def test_calls_without_effect_keep_iterators_valid(tmp_path, line: str) -> None:
    result = run_program(tmp_path, iterating_program(ITERATED, line))

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("line", ["entries.remove(1)", "entries.clear()"])
def test_changes_invalidate_iterators(tmp_path, line: str) -> None:
    result = run_program(tmp_path, iterating_program(ITERATED, line))

    assert result.returncode != 0
    assert "source_mutated" in result.stderr


RESULTS = """class A:
    pub n: string
    fn new(n: string):
        self.n = n
class B(A):
    fn new(n: string):
        super(n)
fn mk(k: string) -> Result[B, string]:
    return Ok(B(k))
fn bad(k: string) -> Result[B, string]:
    return Err(`e{k}`)
fn name(r: Result[A, string]) -> string:
    return match r:
        Ok(a) => a.n
        Err(e) => e
"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            """fn main() -> None:
    let m: map[string, Result[A, string]] = {'a': Ok(A('m'))}
    print(name(m.get('a', mk('x'))))
    print(name(m.get('b', mk('x'))))
    print(name(m.get('b', bad('z'))))
    let q: Result[B, string] = mk('q')
    print(name(m.get('b', q)))
    print(name(q))
    let (_, t) = (1, mk('w'))
    print(name(m.get('b', t)))
    let v = m.get('a', mk(`y`))
    print(name(v))
""",
            "m\nx\nez\nq\nq\nw\nm\n",
            id="calls_and_variables",
        ),
        pytest.param(
            """class H:
    pub r: Result[B, string] = Err('h')
    fn give(self) -> Result[B, string]:
        return self.r
fn main() -> None:
    let m: map[string, Result[A, string]] = {}
    let h: H = H()
    h.r := mk('t')
    print(name(m.get('b', h.r)))
    print(name(m.get('b', name(m.get('b', h.give())) == 't' ? mk('c') : bad('d'))))
    let l: list[Result[B, string]] = [mk('l')]
    print(name(m.get('b', l.get(0))))
    let n: map[string, Result[string, string]] = {}
    let ok: Result[string, string] = n.get('a', Ok(`ok`))
    print(ok == Ok('ok') ? 'ok' : 'no')
    print(match m.get('b', Err(`err`)):
        Ok(a) => a.n
        Err(e) => e)
""",
            "t\nc\nl\nok\nerr\n",
            id="fields_and_choices",
        ),
        pytest.param(
            """fn r(k: string) -> Result[string, B]:
    return k == 'z' ? Err(B('ez')) : Ok(`x`)
fn show(r: Result[Union[int32, string], A]) -> string:
    return match r:
        Ok(v) => `{v}`
        Err(e) => e.n
fn main() -> None:
    let m: map[string, Result[Union[int32, string], A]] = {'a': Ok(1)}
    print(show(m.get('b', r('x'))))
    print(show(m.get('b', r('z'))))
""",
            "x\nez\n",
            id="both_variants",
        ),
    ],
)
def test_get_releases_a_result_that_its_default_converts(tmp_path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, RESULTS + source, expected)
