"""Purity of method values from docs/examples/02-intermediate/35-methods-as-values.sl."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check


def compare_purity(
    binary: Path, folder: Path, capsys: pytest.CaptureFixture[str], source: str, code: str | None
) -> None:
    entry = folder / "main.sl"
    entry.write_text(source)
    args = ["--format=json", str(entry)]
    assert main(["check", *args]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [item["code"] for item in expected] == ([] if code is None else [code])
    result = run_check(binary, folder, *args)
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == expected


APPLY = """fn apply(action: Callable[int32, int32] & {}) -> int32:
    return action(2)
fn main():
"""


@pytest.mark.parametrize("imported", [False, True], ids=["local", "imported"])
@pytest.mark.parametrize("is_static", [False, True], ids=["instance", "static"])
@pytest.mark.parametrize("specialization", ["ordinary", "explicit", "inferred"])
@pytest.mark.parametrize("impure", [False, True], ids=["identity", "prints"])
def test_native_callback_uses_the_declaring_module_and_method_arguments(
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    imported: bool,
    is_static: bool,
    specialization: str,
    impure: bool,
) -> None:
    generic = specialization != "ordinary"
    parameter = "U" if generic else "int32"
    variables = "[U]" if generic else ""
    modifier, receiver = ("static ", "") if is_static else ("", "self, ")
    definition = (
        "class Box:\n"
        f"    pub {modifier}fn change{variables}({receiver}value: {parameter}) -> {parameter}:\n"
        + ("        print(1)\n" if impure else "")
        + "        return value\n"
    )
    if imported:
        (tmp_path / "helpers.sl").write_text("module helpers\nexport " + definition)
        definition = "from helpers import Box\n"
    source = definition + APPLY
    if not is_static:
        source += "    let box = Box()\n"
    owner = "Box" if is_static else "box"
    arguments = "[int32]" if specialization == "explicit" else ""
    source += f"    print(apply({owner}.change{arguments}))\n"
    expected = "E0390" if specialization == "inferred" else "E0393"
    compare_purity(native_check_binary, tmp_path, capsys, source, expected if impure else None)


@pytest.mark.parametrize("inferred", [False, True], ids=["explicit", "inferred"])
@pytest.mark.parametrize(
    ("body", "extra", "inferred_code"),
    [
        ("        noisy()\n", "", "E0390"),
        ("        self.count += 1\n", "", "E0391"),
        (
            "",
            "class Loud(Box):\n"
            "    pub override fn change[V](self, value: V) -> V:\n"
            "        print(1)\n"
            "        return value\n",
            "E0390",
        ),
    ],
    ids=["indirect-print", "receiver-write", "override-renames-parameter"],
)
def test_native_generic_method_callback_tracks_indirect_effects_across_modules(
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    inferred: bool,
    body: str,
    extra: str,
    inferred_code: str,
) -> None:
    (tmp_path / "helpers.sl").write_text(
        "module helpers\n"
        "fn noisy():\n"
        "    print(1)\n"
        "export class Box:\n"
        "    count: int32 = 1\n"
        "    pub fn change[U](self, value: U) -> U:\n"
        f"{body}"
        "        return value\n"
        f"{extra}"
    )
    arguments = "" if inferred else "[int32]"
    source = "from helpers import Box\n" + APPLY + f"    let box = Box()\n    print(apply(box.change{arguments}))\n"
    compare_purity(native_check_binary, tmp_path, capsys, source, inferred_code if inferred else "E0393")
