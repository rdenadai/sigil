from textwrap import dedent

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


@E2E_SKIP
def test_empty_annotated_map_get_returns_fallback(tmp_path) -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: map[string, int32] = {}
            print(values.get('missing', 42))
        """
    )

    result = run_program(tmp_path, source, capture_native_output=True)

    assert result.stdout == "42\n"
    assert result.returncode == 0


@E2E_SKIP
def test_empty_annotated_set_is_constructed(tmp_path) -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: set[int32] = {}
            print(values.len())
        """
    )

    result = run_program(tmp_path, source, capture_native_output=True)

    assert result.stdout == "0\n"
    assert result.returncode == 0


@E2E_SKIP
def test_empty_brace_literal_takes_the_declared_type(tmp_path) -> None:
    # Coverage program: docs/examples/02-intermediate/08g-map-methods.sl
    run_with_asan(
        tmp_path,
        """fn sized(values: map[string, int32] = {}) -> int64:
    return values.len()

fn fresh() -> Option[set[int32]]:
    return {}

fn main() -> None:
    let tables: map[string, map[string, int32]] = {'a': {}}
    tables.get('a', {}).set('x', 1)
    print(tables.get('b', {}))
    print(tables)
    let rows: list[map[string, int32]] = [{}]
    rows.append({})
    print(rows)
    let lists: list[list[string]] = [[]]
    print(lists)
    print(sized())
    print(fresh() ?? {9})
    let maybe: Option[map[string, string]] = {}
    print(maybe ?? {'z': 'z'})
""",
        "{}\n{a: {x: 1}}\n[{}, {}]\n[[]]\n0\n{}\n{}\n",
    )
