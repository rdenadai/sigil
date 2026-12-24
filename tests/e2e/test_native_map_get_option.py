"""`map.get(key)` without a fallback, for a map whose values are an `Option`, under ASan.

Coverage program: docs/examples/02-intermediate/28-json-values.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_a_missing_key_gives_none(tmp_path: Path) -> None:
    source = """
    effect Ask:
        fn key() -> string:
            ...

    fn find[K, V](values: map[K, Option[V]], key: K) -> Option[V]:
        return values.get(key)

    pure fn known(values: map[string, Option[string]]) -> Option[string]:
        return values.get('a')

    fn asked(values: map[string, Option[string]]) -> Option[string] & {Ask}:
        return values.get(perform Ask.key())

    async fn later() -> string:
        return 'a'

    class Holder:
        values: map[string, Option[string]]
        fn new(self, values: map[string, Option[string]]) -> None:
            self.values = values
        async fn read(self) -> Option[string]:
            return self.values.get(await later())

    async fn main() -> None:
        let n = 1
        let values: map[string, Option[string]] = {'a': `x{n}`, 'n': None}
        print(values.get('a'))
        print(values.get('n'))
        print(values.get(key='z'))
        print(values.get('z') ?? 'nobody')
        print('a' |> values.get)
        print(find(values, 'a'))
        print(known(values))
        print(handle asked(values):
            effect Ask.key() => resume 'a')
        print(await Holder(values).read())
        let maybe: Option[map[string, Option[string]]] = values
        print(maybe?.get('a'))
    """
    run_with_asan(tmp_path, source, "x1\nNone\nNone\nnobody\nx1\nx1\nx1\nx1\nx1\nx1\n")
