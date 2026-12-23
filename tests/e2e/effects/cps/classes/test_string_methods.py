"""Templates that interpolate class values whose `to_string` performs."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_template_calls_an_effectful_to_string_in_order(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a template propagates the effects of the methods it calls.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(key: string) -> string:
        ...

class Item:
    name: string = 'item'
    fn to_string(self) -> string & {Choice}:
        return `<{perform Choice.pick(self.name)}>`

class Named(Item):
    inner: Item = Item()
    fn show(self) -> string & {Choice}:
        return `{self.name} {self} {self.inner}`

class Plain:
    fn to_string(self) -> string:
        return 'plain'

fn join(item: Named, plain: Plain) -> string & {Choice}:
    let text: string = `{plain}`
    for index in 0..2:
        text := `{text}{item}{index}`
    try:
        text := `{text}{perform Choice.pick('last')}{plain}`
    finally:
        print(`finally {plain} {text}`)
    if `{item}` == '<item?>':
        print('equal')
    return text

fn main() -> None:
    let mark: string = input()
    let item: Named = Named()
    let shown: string = handle item.show():
        effect Choice.pick(key):
            resume 'first'
            return resume `{key}{mark}`
    print(shown)
    let joined: string = handle join(item, Plain()):
        effect Choice.pick(key) => resume `{key}{mark}`
    print(joined)
    let aborted: string = handle join(item, Plain()):
        effect Choice.pick(key) => abort `aborted {key}`
    print(aborted)
""",
        "item <item?> <item?>\n"
        "finally plain plain<item?>0<item?>1last?plain\n"
        "equal\n"
        "finally plain plain<item?>0<item?>1\n"
        "plain<item?>0<item?>1last?plain\n"
        "aborted item\n",
        input_data="?\n",
    )
