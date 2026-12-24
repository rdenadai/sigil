"""Values of the type `Json` in native programs, under ASan.

Coverage program: docs/examples/02-intermediate/27-json-values.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_literals_conversions_and_reading(tmp_path: Path) -> None:
    source = """
    from std.json import Json

    fn kind(value: Json) -> string:
        return match value:
            None => 'null'
            flag: bool => `bool {flag}`
            number: int64 => `int {number}`
            real: float64 => `float {real}`
            text: string => `text {text}`
            items: list[Json] => `list {len(items)}`
            fields: map[string, Json] => `map {len(fields)}`

    fn main() -> None:
        let small: int32 = 3
        let names: list[string] = [`n{small}`]
        let ages: map[string, int64] = {`Ana{small}`: 41}
        let few: Union[int64, string] = `few{small}`
        let absent: Option[string] = None
        let values: list[Json] = [None, true, small, 1.5, `x{small}`, names, ages, few, absent, {'a': [[]]}]
        for value in values:
            print(kind(value))
        let order: map[string, Json] = {'id': 7, 'tags': ['a', `b{small}`], 'note': None}
        order.set('id', 8)
        order.set('ages', ages)
        let copy: Json = order
        ages.set('Bia', 7)
        print(order)
        print(order.get('missing', 0))
        let tags = order.get('tags', None)
        if tags is list[Json]:
            tags.append({'c': `d{small}`})
        print(copy)
    """
    expected = (
        "null\nbool true\nint 3\nfloat 1.5\ntext x3\nlist 1\nmap 1\ntext few3\nnull\nmap 1\n"
        "{id: 8, tags: [a, b3], note: None, ages: {Ana3: 41}}\n0\n"
        "{id: 8, tags: [a, b3, {c: d3}], note: None, ages: {Ana3: 41}}\n"
    )
    run_with_asan(tmp_path, source, expected)
