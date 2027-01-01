"""The references of text.sl (#700), from the string methods of Python."""

from __future__ import annotations

from functools import partial

LINES = {
    "ascii": ["  Alpha,Beta,Gamma  ", "delta,EPSILON,banana", "\tone, two ,three\n", "aaaa,bbbb,cccc"],
    "unicode": ["  Maçã,AÇÚCAR,pão  ", "ΟΔΟΣ ΣΟΦΟΣ,Σ,ΑΣ.", "Straße,İstanbul,🦊 raposa", " Ω,ﬁm,ǅ "],
    "unchanged": ["lower,kept,text", "no,x,here", "plain,words,only", "same,line,out"],
    "empty": [",,,", "", "   ", ",a,,b,"],
    "nul": ["a\0b,c\0,\0d", "\0,\0\0", " A\0 ,b", "x,y\0z"],
    "long": ["  Banana,APPLE,cherry " * 64, "kiwi,Mango,papaya," * 64],
}
OPERATIONS = ("trim", "split", "lower", "upper", "replace", "join", "pipeline")


def record_of(i: int) -> str:
    return f"  Item-{i},{i * 37 % 1000} ,{i * i}  "


LINES["records"] = [record_of(i) for i in range(4)]


def processed(line: str) -> str:
    return "|".join(piece.lower().replace("a", "xy") for piece in line.strip().split(","))


def reference(operation: str, data: str) -> tuple[list[str], list[int]]:
    lines = LINES[data]
    if operation == "split":
        pieces = [line.split(",") for line in lines]
        return [f"{len(each)}:[{'/'.join(each)}]" for each in pieces], [len(each) for each in pieces]
    if operation in ("template", "template_pipeline"):
        records = [record_of(i) for i in range(len(lines))]
        found = records if operation == "template" else [processed(record) for record in records]
    else:
        change = {
            "trim": str.strip,
            "lower": str.lower,
            "upper": str.upper,
            "replace": lambda line: line.replace("a", "xy"),
            "join": lambda line: "|".join(line.split(",")),
            "pipeline": processed,
        }[operation]
        found = [change(line) for line in lines]
    return [f"[{each}]" for each in found], [len(each) for each in found]


def case(operation: str, data: str) -> tuple[tuple[str, str], partial, int]:
    return (operation, data), partial(reference, operation, data), 20000 if data == "long" else 200000


# The template makes its own lines, so it has one kind of data.
CASES = {
    **{f"text_{each}": case(each, "ascii") for each in ("template", "template_pipeline")},
    **{f"text_{each}_{data}": case(each, data) for data in LINES if data != "records" for each in OPERATIONS},
    # The work of template_pipeline without the template
    "text_pipeline_records": case("pipeline", "records"),
}
