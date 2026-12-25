"""Write categories.h, what std.formats.regex knows about characters beyond tables.h.

Run it by hand for a new version of Unicode, with a Python that has that version:

    python src/runtime/unicode/make_categories.py > src/runtime/unicode/categories.h
"""

from __future__ import annotations

from unicodedata import category, unidata_version

# fmt: off
_NAMES = (
    "Lu", "Ll", "Lt", "Lm", "Lo", "Mn", "Mc", "Me", "Nd", "Nl", "No", "Pc", "Pd", "Ps", "Pe", "Pi", "Pf", "Po",
    "Sm", "Sc", "Sk", "So", "Zs", "Zl", "Zp", "Cc", "Cf", "Cs", "Co", "Cn",
)
# fmt: on
_CHARACTERS = [chr(scalar) for scalar in range(0x110000)]


def _by_mapping(character: str) -> str:
    """What sigil_regex_next_case finds without the table."""
    lower, upper = character.lower(), character.upper()
    if len(lower) == 1 and lower != character:
        return lower
    return upper if len(upper) == 1 else character


def _circles() -> list[tuple[int, int]]:
    """The characters whose circle of cases is not only their lower case and their upper case."""
    circles: dict[str, list[str]] = {}
    for character in _CHARACTERS:
        circles.setdefault(character.casefold(), []).append(character)
    found = []
    for circle in circles.values():
        following = dict(zip(circle, circle[1:] + circle[:1]))
        if any(_by_mapping(character) != other for character, other in following.items()):
            found += [(ord(character), ord(other)) for character, other in following.items()]
    return sorted(found)


def _rows(cells: list[str], width: int) -> str:
    return "\n".join("    " + " ".join(cells[index : index + width]) for index in range(0, len(cells), width))


def main() -> None:
    runs: list[int] = []
    previous = -1
    for scalar, character in enumerate(_CHARACTERS):
        number = _NAMES.index(category(character))
        if number != previous:
            runs.append(scalar << 5 | number)
            previous = number
    print(f"/* Made by make_categories.py for Unicode {unidata_version}; do not edit. */")
    print(f"\n#define CATEGORY_COUNT {len(_NAMES)}")
    for name, first in (("MARKS", "M"), ("DIGITS", "Nd")):
        bits = sum(1 << index for index, found in enumerate(_NAMES) if found.startswith(first))
        print(f"#define CATEGORY_{name} {bits:#x}u")
    names = _rows([f'"{name}",' for name in _NAMES], 15)
    print(f"\nstatic const char CATEGORY_NAMES[CATEGORY_COUNT][3] = {{\n{names}\n}};")
    print(
        "\n/* The first character of each run with one category, shifted by five bits, and the number of the category. */"
    )
    print(f"static const uint32_t CATEGORY_RUNS[] = {{\n{_rows([f'{run:#x},' for run in runs], 12)}\n}};")
    circles = _rows([f"{{{character:#x}, {other:#x}}}," for character, other in _circles()], 6)
    print(
        "\n/* Characters that have more than one other case, or whose upper case is a longer text, and the next one. */"
    )
    print(f"static const uint32_t CASE_CIRCLES[][2] = {{\n{circles}\n}};")


if __name__ == "__main__":
    main()
