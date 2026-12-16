"""Temporary operands for docs/examples/02-intermediate/08a-collection-operations.sl."""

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
            """fn main() -> None:
    let m: map[string, int32] = {'k': 3}
    print(m.get('k', 9))
""",
            "3\n",
            id="literal_key",
        ),
        pytest.param(
            """fn main() -> None:
    let m: map[string, int32] = {'k1': 3}
    print(m.get(`k{1}`, 9))
""",
            "3\n",
            id="interpolated_key",
        ),
        pytest.param(
            """fn main() -> None:
    let m: map[string, int32] = {'1': 3}
    print(m.get(string(1), 9))
""",
            "3\n",
            id="converted_key",
        ),
        pytest.param(
            """fn main() -> None:
    let k = `k{1}`
    let m: map[string, int32] = {k: 3}
    print(m.get(k, 9))
    print(k)
""",
            "3\nk1\n",
            id="variable_key",
        ),
        pytest.param(
            """fn key() -> string:
    return `k{1}`

fn main() -> None:
    let m: map[string, int32] = {'k1': 3}
    print(m.get(key(), 9))
""",
            "3\n",
            id="call_key",
        ),
        pytest.param(
            """class A:
    pub n: string
    fn new(n: string):
        self.n = n

    fn key(self) -> string:
        return self.n

fn main() -> None:
    let a = A('k')
    let m: map[string, int32] = {'k': 3}
    print(m.get(a.key(), 9))
    print(m.get(a.n, 9))
    print(a.n)
""",
            "3\n3\nk\n",
            id="method_key",
        ),
        pytest.param(
            """fn main() -> None:
    let k = `k{1}`
    let m: map[string, int32] = {k: 3}
    print(m.get((len(m) == 1 ? k : 'z'), 9))
    print(k)
""",
            "3\nk1\n",
            id="ternary_key",
        ),
        pytest.param(
            """fn main() -> None:
    let m: map[int32, string] = {1: `v{1}`}
    print(m.get(1, `f{2}`))
    print(m.get(2, `f{2}`))
    let d = 'd'
    print(m.get(1, d))
    print(m.get(2, d))
    print(d)
""",
            "v1\nf2\nv1\nd\nd\n",
            id="fallbacks",
        ),
        pytest.param(
            """fn main() -> None:
    let m: map[string, string] = {}
    m.set('k', `v{1}`)
    m.set(string(5), string(6))
    print(len(m))
""",
            "2\n",
            id="map_set_temporaries",
        ),
        pytest.param(
            """class A:
    pub n: string
    fn new(n: string):
        self.n = n

    fn key(self) -> string:
        return self.n

fn main() -> None:
    let a = A('k')
    let m: map[string, string] = {}
    m.set(a.key(), a.key())
    print(len(m))
    print(a.n)
""",
            "1\nk\n",
            id="map_set_method",
        ),
        pytest.param(
            """fn main() -> None:
    let s: set[string] = {'k'}
    print(s.contains('k'))
    print(s.contains(`k{1}`))
""",
            "true\nfalse\n",
            id="set_contains",
        ),
        pytest.param(
            """fn main() -> None:
    let s: array[string, 1] = !['k']
    print(s.contains('k'))
    print(s.contains(`k{1}`))
""",
            "true\nfalse\n",
            id="array_contains",
        ),
        pytest.param(
            """record K:
    a: string

fn main() -> None:
    let m: map[K, int32] = {K {a: 'x'}: 3}
    print(m.get(K {a: 'x'}, 9))
""",
            "3\n",
            id="record_key",
        ),
        pytest.param(
            """fn main() -> None:
    let m: map[tuple[string, int32], int32] = {('x', 1): 3}
    print(m.get(('x', 1), 9))
""",
            "3\n",
            id="tuple_key",
        ),
        pytest.param(
            """class A:
    pub n: string
    fn new(n: string):
        self.n = n

    fn key(self) -> string:
        return self.n

fn main() -> None:
    let a = A('k')
    let m: list[string] = []
    m.append(a.key())
    print(len(m))
    print(a.n)
""",
            "1\nk\n",
            id="list_append_method",
        ),
        pytest.param(
            """fn main() -> None:
    let m: map[string, int32] = {'k': 3}
    for i in 0..3:
        print(m.get('k', i))
""",
            "3\n3\n3\n",
            id="repeated_lookup",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 4
    let s = `k{i}`
    let m: map[string, int32] = {s: 3}
    print(m.get(string(s), 9))
    m.set(string(s), 5)
    print(m.get(s, 9))
    let l: list[string] = []
    l.append(string(s))
    print(l)
""",
            "3\n5\n[k4]\n",
            id="same_string_cast",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 4
    let m: map[string, int32] = {'k4': 3}
    print(m.get(string(`k{i}`), 9))
    let l: list[string] = []
    l.append(string(`k{i}`))
    l.append(string(string(`k{i}`)))
    print(l)
""",
            "3\n[k4, k4]\n",
            id="temporary_string_cast",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 4
    let l: list[tuple[string, int32]] = []
    let s = `k{i}`
    l.append((s, 1))
    l.append((`z{i}`, 1))
    print(len(l))
    let x: set[tuple[string, int32]] = {(s, 1)}
    print(x.contains((s, 1)))
    print(x.contains((`k{4}`, 1)))
    print(s)
""",
            "2\ntrue\ntrue\nk4\n",
            id="tuple_elements",
        ),
        pytest.param(
            """fn pick(b: bool, a: string) -> string:
    return b ? string(a) : 'z'

fn main() -> None:
    let a = `a{1}`
    let b = len(a) == 2
    let m: map[string, int32] = {'a1': 3}
    print(m.get(b ? string(a) : 'z', 9))
    let l = [string(a)]
    l.append(b ? string(a) : 'z')
    print(l)
    let t: map[tuple[string, int32], int32] = {('a1', 1): 4}
    print(t.get((string(a), 1), 9))
    print(pick(b, a))
    print(string(a))
    a := string(a)
    print(a)
""",
            "3\n[a1, a1]\n4\na1\na1\na1\n",
            id="string_converted_to_string",
        ),
    ],
)
def test_collection_operations_release_temporary_operands(tmp_path, source, expected):
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param("    print(`<{names.get(0)}>`)\n", "<n1>\n", id="template"),
        pytest.param("    print(`<{scores.get('k', 'none')}>`)\n", "<n2>\n", id="map_template"),
        pytest.param(
            "    let found = match box.items.get(0):\n        'n1' => box.items.get(0)\n        _ => name(3)\n    print(found)\n",
            "n1\n",
            id="field_match",
        ),
    ],
)
def test_method_results_are_released_once(tmp_path, body: str, expected: str) -> None:
    source = f"""record Box:
    items: list[string]

fn name(n: int32) -> string:
    return `n{{n}}`

fn main() -> None:
    let names: list[string] = [name(1)]
    let scores: map[string, string] = {{'k': name(2)}}
    let box = Box {{ items: names }}
{body}"""
    run_with_asan(tmp_path, source, expected)


def test_operands_do_not_grow_the_stack_in_a_loop(tmp_path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let values: list[int32] = [0]
    let fixed: array[int32, 1] = ![0]
    let counts: map[int32, int32] = {1: 0}
    let last: int32 = 0
    for i in 0..1000000:
        fixed.set(0, i)
        counts.set(1, fixed.get(0))
        last := counts.get(1, 0) + values.get(0)
    print(last)
""",
        "999999\n",
    )
