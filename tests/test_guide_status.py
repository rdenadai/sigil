"""Keep the guide, the SEPs, and the examples linked to each other, with matching status labels."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "lang"
PROPOSALS = ROOT / "docs" / "proposals"
EXAMPLES = ROOT / "docs" / "examples"
SEPS = {path.name[:3]: path for path in sorted(PROPOSALS.glob("[0-9][0-9][0-9]-*.md"))}
# Pages that lead to feature pages and specify nothing themselves.
UNSPECIFIED = {GUIDE / "getting-started.md", GUIDE / "features.md"}
GUIDE_PAGES = sorted(path for path in GUIDE.rglob("*.md") if path.name != "README.md" and path not in UNSPECIFIED)
# These SEPs describe commands, which no example program shows.
WITHOUT_EXAMPLE = {"034", "035", "036"}


def link_targets(text: str) -> list[str]:
    """The targets of the inline links and images of a page, without those in code."""
    text = re.sub(r"^(```+).*?^\1", "", text, flags=re.MULTILINE | re.DOTALL)
    text = re.sub(r"(`+)(?!`).*?(?<!`)\1(?!`)", "code", text)
    return re.findall(r"\]\(([^)\s]+)\)", text)


def anchors(page: Path) -> set[str]:
    """The heading anchors of a page, as Forgejo and GitHub build them."""
    text = re.sub(r"^(```+).*?^\1", "", page.read_text(), flags=re.MULTILINE | re.DOTALL)
    found: set[str] = set()
    for heading in re.findall(r"^#{1,6} (.+?)\s*$", text, re.MULTILINE):
        slug = re.sub(r"[^\w\- ]", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).lower()).replace(" ", "-")
        repeated = sum(1 for anchor in found if re.fullmatch(rf"{re.escape(slug)}(-\d+)?", anchor))
        found.add(f"{slug}-{repeated}" if repeated else slug)
    return found


def linked(page: Path, text: str) -> set[Path]:
    return {(page.parent / target.split("#")[0]).resolve() for target in link_targets(text)}


def frontmatter(number: str) -> dict[str, str]:
    return dict(re.findall(r"^([a-z-]+):[ \t]*(.*?)[ \t]*$", SEPS[number].read_text().split("---\n")[1], re.MULTILINE))


AVAILABLE = [number for number in SEPS if frontmatter(number)["status"] in {"implemented", "partial"}]


def test_guide_chapter_status_matches_index():
    valid = {"implemented", "partial", "reserved", "proposed"}
    for index in GUIDE.glob("[0-9][0-9]-*/README.md"):
        entries = re.findall(r"\]\(([^)]+\.md)\) - (\w+)", index.read_text())
        assert entries, f"No chapter entries found in {index}"
        for filename, expected in entries:
            page = index.parent / filename
            match = re.search(r"^\*\*Status: (\w+)\.\*\*", page.read_text(), re.MULTILINE)
            assert match, f"Missing status in {page}"
            assert expected in valid and match.group(1) == expected, page


@pytest.mark.parametrize(
    "page", [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))], ids=lambda page: str(page.relative_to(ROOT))
)
def test_relative_links_resolve(page: Path):
    for target in link_targets(page.read_text()):
        if re.match(r"[a-z]+:", target):
            continue
        path, _, anchor = target.partition("#")
        destination = (page.parent / path).resolve() if path else page
        assert destination.exists(), f"{page}: {target}"
        if anchor:
            assert anchor in anchors(destination), f"{page}: {target}"


@pytest.mark.parametrize("page", GUIDE_PAGES, ids=lambda page: str(page.relative_to(GUIDE)))
def test_guide_page_ends_with_its_seps(page: Path):
    last = page.read_text().rstrip("\n").splitlines()[-1]
    assert last.startswith("Designed in: "), page
    assert linked(page, last) and linked(page, last) <= set(SEPS.values()), page


@pytest.mark.parametrize("number", AVAILABLE)
def test_available_sep_links_its_guide_page_and_example(number: str):
    page = SEPS[number]
    match = re.search(r"^> \*\*Status:\*\*.*\n(?:>.*\n)*\n(\*\*Guide:\*\* .*)$", page.read_text(), re.MULTILINE)
    assert match, f"{page}: no guide line under the status block"
    guide, _, example = match[1].partition("**Example:**")
    assert linked(page, guide), page
    for target in linked(page, guide):
        last = target.read_text().rstrip("\n").splitlines()[-1]
        assert page in linked(target, last), f"{target} does not name SEP-{number}"
    assert number in WITHOUT_EXAMPLE or linked(page, example), page
    assert all(target.is_relative_to(EXAMPLES) for target in linked(page, example)), page


def test_feature_index_matches_the_seps():
    index = GUIDE / "features.md"
    rows = re.findall(
        r"^\| (\[.+\]\(.+?\)) \| (\[(\d{3})\]\(.+?\)) \| (.*?) ?\| (\w+) \|$", index.read_text(), re.MULTILINE
    )
    assert len(rows) == sum(line.startswith("| [") for line in index.read_text().splitlines())
    for feature, sep, number, example, status in rows:
        assert linked(index, sep) == {SEPS[number]}, feature
        assert status == frontmatter(number)["status"], feature
        assert all(target.is_relative_to(EXAMPLES) for target in linked(index, example)), feature
        [page] = linked(index, feature)
        assert SEPS[number] in linked(page, page.read_text().rstrip("\n").splitlines()[-1]), feature
    assert set(AVAILABLE) <= {row[2] for row in rows}


def test_proposal_index_matches_the_frontmatter():
    index = (PROPOSALS / "README.md").read_text()
    rows = {
        row[0]: row[1:]
        for row in re.findall(r"^\| \[(\d{3})\]\((.+?)\) \|" + r" *(.*?) *\|" * 6 + "$", index, re.MULTILINE)
    }
    assert rows.keys() == SEPS.keys()
    for number, (filename, title, *fields) in rows.items():
        data = frontmatter(number)
        assert filename == SEPS[number].name
        assert re.search(rf"^# {re.escape(title)}$", SEPS[number].read_text(), re.MULTILINE), number
        assert fields == [data[key] for key in ("status", "proposed", "approved", "implemented", "superseded-by")], (
            number
        )
