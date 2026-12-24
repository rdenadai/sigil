"""Functions with records and tuples for `test_exact_operations.py`.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

SOURCE = """record Pair:
    x: int8
    y: int8 = 5

record Span:
    first: int8
    last: int8
    invariant first <= last

record Nested:
    on: bool = true
    pair: Pair
    span: Span
    empty: Option[int8] = None
    parts: tuple[int8, bool]

record Cell[T]:
    value: T
    other: Option[T]

pure fn nested(a: int8, b: int8) -> Nested:
    let span = Span { first: min(a, b), last: max(a, b) }
    return Nested { span: span, pair: Pair { x: a // b }, parts: (b, a > b) }

pure fn swapped(p: Pair) -> Pair:
    return Pair { x: p.y, y: p.x }

"""

_TWO = ["int8", "int8"]

FUNCTIONS: dict[str, tuple[list[str], str, str]] = {
    "record_fields": (_TWO, "int8", "let p = swapped(Pair { x: a, y: b })\n    return p.x // p.y"),
    "record_order": (
        _TWO,
        "int8",
        "let c = a\n    let p = Pair { y: c := c // b, x: c := c + 100 }\n    return p.x - p.y",
    ),
    "record_default": (_TWO, "int8", "return Pair { x: a }.y + nested(a, b).pair.y + nested(a, b).pair.x"),
    "record_spread": (
        _TWO,
        "int8",
        "let p = Pair { x: a, y: b }\n    let q = Pair { x: 3, ...p }\n    let r = Pair { ...p, y: 4 }\n"
        "    return q.x - r.y + r.x",
    ),
    "record_equality": (_TWO, "bool", "return Pair { x: a, y: b } == swapped(Pair { x: 7, y: a })"),
    "record_nested_equality": (_TWO, "bool", "return nested(a, b) == nested(b, a)"),
    "record_clone": (_TWO, "bool", "return Pair { x: a, y: b }.clone() == Pair { x: b, y: a }"),
    "record_invariant": (_TWO, "int8", "let s = Span { first: a, last: b }\n    return s.last - s.first"),
    "record_generic": (
        _TWO,
        "int8",
        "let c = Cell { value: a, other: b > 3 ? b : None }\n    return c.other ?? c.value",
    ),
    "record_branches": (
        _TWO,
        "int8",
        "let p = a > b ? Pair { x: a } : Pair { x: b, y: a }\n    if a == 9:\n        p := swapped(p)\n    return p.x - p.y",
    ),
    "record_pattern": (
        _TWO,
        "int8",
        "return match Pair { x: a, y: b }:\n        Pair { x: 3, y } => y\n"
        "        Pair { x, ..._ } if x > 100 => x + b\n        Pair { x: n, y: 1 or 2 } => n\n        _ => 0",
    ),
    "record_destructured": (_TWO, "int8", "let Pair { x, y: z } = swapped(Pair { x: a, y: b })\n    return x - z"),
    "record_loop": (
        _TWO,
        "int8",
        "let p = Pair { x: a }\n    p := Pair { ...p, y: p.y + b }\n    p := Pair { ...p, y: p.y + b }\n    return p.y",
    ),
    "tuple_fields": (_TWO, "int8", "let t = (a // b, (b, true))\n    let (c, (d, _)) = t\n    return c - d"),
    "tuple_swapped": (_TWO, "int8", "let c = a\n    let d = b\n    (c, d) := (d, c)\n    return c - d"),
    "tuple_rest": (
        _TWO,
        "int8",
        "let (c, ...rest) = (a, b, a)\n    let (d, ...others) = rest\n    let (e,) = others\n    return c + d * e",
    ),
    "tuple_equality": (_TWO, "bool", "return (a, b, a > b) == (b, a, false)"),
    "tuple_pattern": (
        _TWO,
        "int8",
        "return match (a, b > 3):\n        (3, _) => b\n        (n, true) if n < 9 => n - 100\n        (_, on) => on ? 1 : 2",
    ),
    "tuple_option": (
        _TWO,
        "int8",
        "let t: Option[tuple[int8, int8]] = a == b ? None : (a, b)\n    return match t:\n"
        "        (c, d) => c - d\n        None => 1",
    ),
}
