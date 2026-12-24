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

SOURCE += """record Bag:
    items: list[int8]
    other: Option[list[int8]] = None

fn add(items: list[int8], value: int8) -> list[int8]:
    if value > 100:
        return items
    items.append(value)
    if value < -100:
        items.set(0, 1)
        return [value]
    return items

const WORD = 'ab'

record Word:
    text: string = 'b'
    size: int8

pure fn word(n: int8) -> string:
    if n > 100:
        return ''
    return n > 0 ? 'a\\n' : n < -9 ? 'b' : WORD

fn put(items: array[int8, 2], value: int8) -> None:
    if value == 0:
        return None
    items.set(1, value)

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
    "list_index": (_TWO, "int8", "return [a, b, a].get(a)"),
    "list_wide_index": (["int64", "int8"], "int8", "let c = [b, -b]\n    return c.get(a)"),
    "array_index": (_TWO, "int8", "let c = ![a, b]\n    c.set(b, 9)\n    return c.get(a) + c.get(0)"),
    "list_changes": (
        _TWO,
        "int8",
        "let c: list[int8] = []\n    c.append(a)\n    c.append(b)\n    c.set(a, 7)\n    let d = c\n"
        "    d.append(5)\n    return c.get(b) - c.get(2)",
    ),
    "list_length": (_TWO, "int64", "let c = [a]\n    if b > 3:\n        c.append(b)\n    return c.len() + len(c)"),
    "list_branches": (
        _TWO,
        "int8",
        "let c = [a, b]\n    if a > b:\n        c.append(1)\n        c.set(0, b)\n    else if a == b:\n        c := [4]\n"
        "    return c.get(c.len() - 1) - c.get(0)",
    ),
    "list_choice": (_TWO, "int8", "let c = [a]\n    let d = b > 0 ? c : [a, b, b]\n    return d.get(a) + c.get(0)"),
    "list_called": (
        _TWO,
        "int8",
        "let c = [a]\n    let d = add(c, b)\n    return c.get(0) + d.get(d.len() - 1) + int8(c.len())",
    ),
    "array_called": (_TWO, "int8", "let c = ![a, a]\n    put(c, b)\n    return c.get(1) // c.get(0)"),
    "list_in_a_record": (
        _TWO,
        "int8",
        "let c = [a]\n    let d = Bag { items: c, other: c }\n    let (e, _) = (c, 1)\n    c.append(b)\n    c.set(0, 3)\n"
        "    return d.items.get(0) - e.get(0) + int8(d.items.len()) + (d.other ?? c).get(b)",
    ),
    "list_in_an_option": (
        _TWO,
        "int8",
        "let c = [a]\n    let d: Option[list[int8]] = b > 0 ? c : None\n    c.append(b)\n"
        "    return match d:\n        None => 0\n        e: list[int8] => e.get(1)",
    ),
    "list_taken_apart": (
        _TWO,
        "int8",
        "let c = [a]\n    let d = [b, b]\n    (c, d) := (d, c)\n    let ((e, _), ...rest) = ((c, 1), d, 2)\n    e.append(4)\n"
        "    d.append(6)\n    let (f, _) = rest\n    return match (c, d):\n        (g, h) if a > b => g.get(2) - f.get(0)\n"
        "        (g, h) => h.get(1) + int8(f.len())",
    ),
    "list_copies": (
        _TWO,
        "int8",
        "let c = [a, b]\n    let d = c.clone()\n    let e = [b, ...c, ...d, a]\n    c.set(0, 0)\n    d.append(b)\n"
        "    return e.get(b) - d.get(a)",
    ),
    "list_equality": (_TWO, "bool", "let c = [a, b]\n    if a > 9:\n        c.append(0)\n    return c == [b, a]"),
    "list_membership": (_TWO, "bool", "let c = [a, 7, 100]\n    return b in c or c.contains(b + 1) or a not in [b]"),
    "list_of_records": (
        _TWO,
        "int8",
        "let c = [Pair { x: a, y: b }, Pair { x: 1 }]\n    c.set(b, swapped(c.get(0)))\n    return c.get(1).x - c.get(0).y",
    ),
    "list_order": (
        _TWO,
        "int8",
        "let c = a\n    let d = [c := c // b, c := c + 1]\n    d.set(c := c - 2, c)\n    return d.get(0) + d.get(1)",
    ),
    "string_length": (_TWO, "int8", "return a // int8(word(b).len() + len('\\u{1f600}') - 1)"),
    "string_equality": (_TWO, "bool", "return word(a) == word(b) or word(a) == '\\u{61}b' and word(b) != ''"),
    "string_match": (
        _TWO,
        "int8",
        "return match word(a):\n        'a\\n' or 'c' => 1 // b\n        '' if b > 3 => 2\n        _ => int8(word(a).len())",
    ),
    "string_fields": (
        _TWO,
        "bool",
        "let w = a > b ? Word { size: a } : Word { text: word(b), size: a }\n"
        "    return w == Word { text: 'ab', size: b } or w.text == 'b'",
    ),
    "string_list": (
        _TWO,
        "int8",
        "let c = [word(a), WORD]\n    c.append(word(b))\n    c.set(1, 'b')\n"
        "    return 'ab' in c ? 1 : c.contains('') ? 2 : c.get(0) in ['b'] ? 3 : 4",
    ),
    "string_template": (
        _TWO,
        "int8",
        "let s = `{a // b} {word(a)}`\n    let t = `ab`\n    return t == word(b) ? 1 : 0",
    ),
    "string_option": (
        _TWO,
        "int8",
        "let s: Option[string] = a > 0 ? word(b) : None\n    return (s ?? 'a').len() == 1 ? 2 : match s:\n        'ab' => b\n        _ => 3",
    ),
}
