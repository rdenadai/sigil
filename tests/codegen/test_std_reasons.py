"""The C runtime makes the reasons of the errors of std by number, so its enums must follow those of src/std.

Coverage: docs/examples/02-intermediate/22-files.sl.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SRC = Path(__file__).parents[2] / "src"
IN_C = "\n".join((SRC / "runtime" / name).read_text() for name in ("std/results.h", "matrix/matrix.h"))


def _in_sigil(module: str) -> tuple[str, list[str]]:
    source = next((SRC / "std").glob(f"*/{module}.sl")).read_text()
    [(name, body)] = re.findall(r"^export enum (\w+Reason):\n((?:    .+\n)+)", source, re.MULTILINE)
    return name, [line.strip() for line in body.splitlines()]


@pytest.mark.parametrize("module", ["io", "net", "process", "shared", "worker", "matrix", "random"])
def test_the_numbers_in_c_are_those_of_the_variants(module: str) -> None:
    enum, variants = _in_sigil(module)
    prefix = f"{module.upper()}_"
    names = re.findall(rf"\b({prefix}[A-Z_]+)\b", "\n".join(re.findall(r"enum \{(.*?)\}", IN_C, re.DOTALL)))
    names = [name for name in names if name != "MATRIX_FINE"]
    assert ["".join(part.capitalize() for part in name.removeprefix(prefix).split("_")) for name in names] == [
        variant.partition(" ")[0] for variant in variants
    ]
    # Only Other has a field, which `sigil_enum_with_number` writes.
    with_fields = [variant for variant in variants if " " in variant]
    assert with_fields == ([] if enum in ("MatrixReason", "RandomReason") else ["Other { errno: int32 }"])


def test_every_reason_without_a_field_has_its_constant() -> None:
    cells = re.search(r"cells\[\] = \{(.*?)\};", (SRC / "runtime/enums.c").read_text(), re.DOTALL)
    assert cells is not None
    tags = [int(tag) for tag in re.findall(r"\.tag = (\d+)", cells[1])]
    assert tags == list(range(len(tags)))
    assert len(tags) >= max(len(_in_sigil(module)[1]) for module in ("io", "net", "process", "matrix", "random"))
