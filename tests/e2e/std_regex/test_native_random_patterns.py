"""Random patterns and texts, compared with the `re` of Python.

Coverage program: docs/examples/02-intermediate/30-regular-expressions.sl.
"""

from pathlib import Path
from random import Random

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.std_regex.pattern_program import by_python, search

pytestmark = E2E_SKIP

LETTERS = "abAB1_ -éÉ\n"
SINGLE = ["a", "b", "ab", "é", ".", r"\d", r"\w", r"\s", r"\W", r"\D", r"\S", "[ab]", "[^a]", "[a-c1-]", r"[\w-]"]
PLACES = ["^", "$", r"\b", r"\B"]
COUNTS = ["*", "+", "?", "{2}", "{1,}", "{0,2}", "{2,3}"]


def pattern(random: Random, depth: int) -> tuple[str, bool]:
    """A pattern, and whether it can match without a character.

    Python and an automaton differ in the groups of a repeat whose part can be empty, so none is made.
    """
    kind = random.random()
    if depth == 0 or kind < 0.25:
        return (random.choice(PLACES), True) if random.random() < 0.1 else (random.choice(SINGLE), False)
    if kind < 0.5:
        parts = [pattern(random, depth - 1) for _ in range(random.randint(2, 3))]
        return "".join(part for part, _ in parts), all(empty for _, empty in parts)
    if kind < 0.65:
        parts = [pattern(random, depth - 1) for _ in range(random.randint(2, 3))]
        if random.random() < 0.2:
            parts.insert(random.randint(0, len(parts)), ("", True))
        return f"(?:{'|'.join(part for part, _ in parts)})", any(empty for _, empty in parts)
    part, empty = pattern(random, depth - 1)
    if kind < 0.8:
        return f"({part})", empty
    if empty:
        return part, empty
    count = random.choice(COUNTS)
    return f"(?:{part}){count}{random.choice(['', '?'])}", count[0] in "*?" or count.startswith("{0")


def test_random_patterns_find_what_python_finds(tmp_path: Path) -> None:
    random = Random(73)
    cases = []
    for _ in range(3000):
        switches = "".join(switch for switch in "ims" if random.random() < 0.15)
        # Python before 3.14 finds no `\\B` in an empty text.
        text = "".join(random.choice(LETTERS) for _ in range(random.randint(1, 12)))
        cases.append(((f"(?{switches})" if switches else "") + pattern(random, 4)[0], text))
    for case, found in zip(cases, search(tmp_path, cases), strict=True):
        assert found == by_python(*case), case
