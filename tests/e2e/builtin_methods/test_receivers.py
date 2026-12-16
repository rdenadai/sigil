"""Methods on literals and in generic functions, for docs/examples/01-basics/05b-string-methods.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_methods_follow_any_expression(tmp_path) -> None:
    source = """fn main() -> None:
    let names: list[string] = ['a', 'b']
    print(', '.join(names))
    print(string(3).trim())
    print(` {names.len()} `.trim())
    print([3, 1].contains(1))
    print({1, 2}.contains(3))
    print({'a': `{1}`}.get('a', ''))
    print(![1, 2].get(1))
    for part in 'x-y'.split('-'):
        print(part)
    '-'.join(names)
    let maybe: Option[list[string]] = [`c{1}`]
    let empty: Option[list[string]] = None
    print((maybe ?? names).len())
    print((empty ?? names).len())
    print((true ? names : [`d{1}`]).len())
    print((false ? names : [`d{1}`]).get(0))
"""
    run_with_asan(tmp_path, source, "a, b\n3\n2\ntrue\nfalse\n1\n2\nx\ny\n1\n2\n2\nd1\n")
