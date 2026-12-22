"""The diagnostic code table: SEP-034 lists it, and every analyzer error carries one of its codes."""

import ast
import re
from pathlib import Path

from src.diagnostic_codes import CODES

ROOT = Path(__file__).resolve().parents[2]
SEP = ROOT / "docs" / "proposals" / "034-structured-diagnostics.md"
_SEP_ROW = re.compile(r"^\| `(E\d{4})` \| (.+) \|$")


def _sep_meaning(title: str, link: str) -> str:
    return f"{title} ([SEP-{link[:3]}]({link}))" if link else title


def test_sep_table_matches_code_list() -> None:
    rows = [match.groups() for line in SEP.read_text().splitlines() if (match := _SEP_ROW.match(line))]

    assert rows == [(code, _sep_meaning(title, link)) for code, title, link in CODES]


def _raises_analyzer_error(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr == "_raise_error"
    return isinstance(func, ast.Name) and func.id in {"SemanticError", "TypeMismatchError"}


def test_every_analyzer_error_has_a_code() -> None:
    uncoded = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and _raises_analyzer_error(node)
                and not any(keyword.arg == "code" for keyword in node.keywords)
            ):
                uncoded.append(f"{path.relative_to(ROOT)}:{node.lineno}")

    assert uncoded == []


def test_codes_in_source_are_listed() -> None:
    known = {code for code, _, _ in CODES}
    used = {
        (path.relative_to(ROOT).as_posix(), code)
        for path in (ROOT / "src").rglob("*.py")
        for code in re.findall(r"[\"'](E\d{4})[\"']", path.read_text())
    }

    assert sorted(entry for entry in used if entry[1] not in known) == []
