"""Write tables.h, the properties and the case mappings of all characters.

Run it by hand for a new version of Unicode, with a Python that has that version:

    curl -O https://www.unicode.org/Public/15.1.0/ucd/DerivedCoreProperties.txt
    python src/runtime/unicode/make_tables.py < DerivedCoreProperties.txt > src/runtime/unicode/tables.h

The case mappings are those of Python. `unicodedata` lacks the properties, so they come from that file.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable
from unicodedata import unidata_version

_LINE = re.compile(r"([0-9A-F]+)(?:\.\.([0-9A-F]+))? *; (\w+)")
_SURROGATES = range(0xD800, 0xE000)


def _rows(rows: Iterable[tuple[int, ...]], width: int) -> str:
    """Write the rows of a table, `width` on each line."""
    cells = ["{" + ", ".join(hex(cell) if cell > 9 else str(cell) for cell in row) + "}," for row in rows]
    return "\n".join("    " + " ".join(cells[index : index + width]) for index in range(0, len(cells), width))


def _property(data: str, name: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for first, last, found in _LINE.findall(data):
        if found != name:
            continue
        low, high = int(first, 16), int(last or first, 16)
        if ranges and ranges[-1][1] + 1 == low:
            low = ranges.pop()[0]
        ranges.append((low, high))
    return ranges


def _mappings(upper: bool) -> tuple[list[tuple[int, int, int, int]], list[tuple[int, ...]]]:
    """Return the runs of characters that move by the same distance, and the texts of the ones that become longer."""
    runs: list[tuple[int, int, int, int]] = []
    longer: list[tuple[int, ...]] = []
    for scalar in range(0x110000):
        if scalar in _SURROGATES:
            continue
        text = chr(scalar)
        mapped = text.upper() if upper else text.lower()
        assert len(mapped.encode()) <= 3 * len(text.encode()), "sigil_string_lower and _upper reserve this much"
        if len(mapped) > 1:
            runs.append((scalar, scalar, 0, len(longer)))
            longer.append((*map(ord, mapped), *[0] * (3 - len(mapped))))
        elif mapped != text:
            distance = ord(mapped) - scalar
            if runs and runs[-1][2] != 0 and runs[-1][3] == distance:
                first, last, step, _ = runs[-1]
                gap = scalar - last
                if gap <= 2 and (first == last or gap == step):
                    runs[-1] = (first, scalar, gap, distance)
                    continue
            runs.append((scalar, scalar, 1, distance))
    return runs, longer


def main() -> None:
    data = sys.stdin.read()
    if f"DerivedCoreProperties-{unidata_version}.txt" not in data:
        sys.exit(f"This Python has Unicode {unidata_version}: give the DerivedCoreProperties.txt of that version")
    print("/* Made by make_tables.py; do not edit. */")
    print(f'\n#define SIGIL_UNICODE_VERSION "{unidata_version}"')
    print("\ntypedef struct {\n    uint32_t first, last;\n} unicode_range;")
    print(
        "\n/* Each `step`-th character from `first` to `last` moves by `distance`. With a step of zero, the character becomes\n * two or three: `distance` is their row in the table of longer ones. */"
    )
    print("typedef struct {\n    uint32_t first, last, step;\n    int32_t distance;\n} case_run;")
    for name in ("Alphabetic", "Cased", "Case_Ignorable"):
        print(f"\nstatic const unicode_range {name.upper()}[] = {{\n{_rows(_property(data, name), 6)}\n}};")
    for name, upper in (("LOWER", False), ("UPPER", True)):
        runs, longer = _mappings(upper)
        print(f"\nstatic const case_run {name}[] = {{\n{_rows(runs, 4)}\n}};")
        print(f"\nstatic const uint32_t LONGER_{name}[][3] = {{\n{_rows(longer, 4)}\n}};")


if __name__ == "__main__":
    main()
