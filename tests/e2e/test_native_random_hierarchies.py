"""Random class hierarchies against Python, for docs/examples/02-intermediate/15-constructors-and-c3.sl.

Python has the same method resolution order, so the same classes in Python give the expected output.
"""

import contextlib
import io
import random

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]

TYPES = {"int": "int32", "text": "string", "list": "list[string]", "option": "Option[string]"}


def class_order(chooser: random.Random, count: int) -> list[tuple[list[int], type]]:
    """Choose bases that have a consistent resolution order."""
    classes: list[tuple[list[int], type]] = []
    while len(classes) < count:
        bases = chooser.sample(range(len(classes)), min(len(classes), chooser.choice([0, 1, 1, 2, 2, 3])))
        try:
            kind = type(f"K{len(classes)}", tuple(classes[base][1] for base in bases), {})
        except TypeError:
            continue
        classes.append((bases, kind))
    return classes


def hierarchy(seed: int) -> tuple[str, str, str]:
    """Return a library, a program that uses it, and the output of the same classes in Python."""
    chooser = random.Random(seed)
    classes = class_order(chooser, chooser.randint(5, 8))
    imported = chooser.randint(2, len(classes) - 2)
    qualified = seed % 2 == 0
    sources = ["", "import lib\n" if qualified else f"from lib import {', '.join(f'K{i}' for i in range(imported))}\n"]
    model = ""
    fields: list[list[tuple[str, str]]] = []
    chains: set[int] = set()

    def ancestors(index: int) -> list[int]:
        return [int(kind.__name__[1:]) for kind in classes[index][1].__mro__[:-1]]

    def name(index: int, *, inside: bool) -> str:
        return f"lib.K{index}" if qualified and index < imported and not inside else f"K{index}"

    for index, (bases, _) in enumerate(classes):
        library = index < imported
        own = [(f"f{index}_{number}", chooser.choice(list(TYPES))) for number in range(chooser.randint(0, 3))]
        fields.append(own)
        written = ", ".join(name(base, inside=library) for base in bases)
        source = f"{'export ' if library else ''}class K{index}{f'({written})' if bases else ''}:\n"
        model += f"class K{index}({', '.join(f'K{base}' for base in bases)}):\n"
        model += "    def __init__(self):\n        for kind in type(self).__mro__[:-1]: kind.fill(self)\n"
        model += "    def fill(self):\n        pass\n"
        for field, kind in own:
            number = chooser.randint(0, 99)
            source += f"    pub {field}: {TYPES[kind]} = "
            source += {"int": f"{number}", "list": f"[`{field}{{{number}}}`]"}.get(
                kind, f"`{field}{{{number}}}`"
            ) + "\n"
            value = {"int": f"{number}", "list": f"['{field}{number}']"}.get(kind, f"'{field}{number}'")
            model += f"        self.{field} = {value}\n"
        shown = "".join(f" {{self.{field}}}" for field, kind in own if kind in {"int", "text"})
        source += f"    pub fn own{index}(self) -> string:\n        return `K{index}{shown}`\n"
        model += f"    def own{index}(self):\n        return f'K{index}{shown}'\n"
        inherits = any(set(ancestors(base)) & chains for base in bases)
        if inherits and chooser.random() < 0.6 or not bases:
            chains.add(index)
            before = "{super.chain()} " if inherits else ""
            source += f"    pub {'override ' if inherits else ''}fn chain(self) -> string:\n"
            source += f"        return `{before}{{self.own{index}()}}`\n"
            model += (
                f"    def chain(self):\n        return f'{before.replace('super', 'super()')}{{self.own{index}()}}'\n"
            )
        sources[not library] += source

    functions = ""
    main = "fn main() -> None:\n"
    step = 0
    for index in range(len(classes)):
        main += f"    let o{index} = {name(index, inside=False)}()\n"
        model += f"o{index} = K{index}()\n"
        for base in ancestors(index):
            step += 1
            view, static = f"v{step}", name(base, inside=False)
            functions += f"fn pass{step}(value: {static}) -> {static}:\n    let held: Option[{static}] = value\n"
            functions += "    return held ?? value\n"
            main += f"    let {view} = pass{step}(o{index})\n"
            model += f"{view} = o{index}\n"
            for owner in ancestors(base):
                for field, kind in fields[owner]:
                    place = f"{view}.{field}"
                    if kind == "int":
                        main += f"    {place} := {place} + {step}\n    print({place})\n"
                        model += f"{place} += {step}\nprint({place})\n"
                    elif kind == "list":
                        main += f"    {place}.append(`{{{step}}}`)\n    print({place})\n"
                        model += f"{place}.append('{step}')\nprint('[' + ', '.join({place}) + ']')\n"
                    else:
                        shown = f"{place} ?? '-'" if kind == "option" else place
                        main += f"    {place} := `w{{{step}}}`\n    print({shown})\n"
                        model += f"{place} = 'w{step}'\nprint({place})\n"
                main += f"    print({view}.own{owner}())\n"
                model += f"print({view}.own{owner}())\n"
            if set(ancestors(base)) & chains:
                main += f"    print({view}.chain())\n"
                model += f"print({view}.chain())\n"
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exec(model, {})
    return sources[0], sources[1] + functions + main, output.getvalue()


@pytest.mark.parametrize("seed", range(6))
def test_random_hierarchy_behaves_as_in_python(tmp_path, seed: int) -> None:
    library, program, expected = hierarchy(seed)
    (tmp_path / "lib.sl").write_text(library)

    run_with_asan(tmp_path, program, expected)
