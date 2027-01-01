"""Keep the guide, the SEPs, and the examples linked to each other, with matching status labels."""

import re
from argparse import ArgumentParser, _SubParsersAction
from pathlib import Path

import pytest

from src.analyzer.standard import standard_functions
from src.analyzer.types import FunctionType, SemanticType
from src.cli.command import COMMANDS
from src.cli.command import _parser as sigil_parser
from src.main import build_parser as sigilc_parser
from src.parser.schema import ASTNode, ASTType

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "lang"
PROPOSALS = ROOT / "docs" / "proposals"
EXAMPLES = ROOT / "docs" / "examples"
SEPS = {path.name[:3]: path for path in sorted(PROPOSALS.glob("[0-9][0-9][0-9]-*.md"))}
# Pages that lead to feature pages and specify nothing themselves.
UNSPECIFIED = {GUIDE / "getting-started.md", GUIDE / "features.md"}
GUIDE_PAGES = sorted(path for path in GUIDE.rglob("*.md") if path.name != "README.md" and path not in UNSPECIFIED)
# These SEPs describe commands, which no example program shows.
# 122: its delivered part is `test` syntax that only the compiler written in Sigil reads.
# 099: the compiler itself, which no example program shows.
WITHOUT_EXAMPLE = {"034", "035", "036", "099", "122"}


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
        r"^\| (\[.+\]\(.+?\)) \| (\[(\d{3})\]\(.+?\)) \| (.*?) ?\| ([a-z-]+) \|$", index.read_text(), re.MULTILINE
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
    entries = re.findall(r"^\| \[(\d{3})\]\((.+?)\) \|" + r" *(.*?) *\|" * 6 + "$", index, re.MULTILINE)
    assert [row[0] for row in entries] == sorted(SEPS)
    rows = {row[0]: row[1:] for row in entries}
    for number, (filename, title, *fields) in rows.items():
        data = frontmatter(number)
        assert filename == SEPS[number].name
        assert re.search(rf"^# {re.escape(title)}$", SEPS[number].read_text(), re.MULTILINE), number
        assert fields == [data[key] for key in ("status", "proposed", "approved", "implemented", "superseded-by")], (
            number
        )


def as_documented(signature: str) -> str:
    """Write a function that returns a Task as an `async fn`, a type by its own name, and leave out `self`."""
    signature = re.sub(r"\bsigil_module_\w+___", "", signature).replace("[none", "[None").replace("-> none", "-> None")
    # The parameters of the function of a worker follow it.
    signature = signature.replace("(entry: Callable[A, R])", "(entry: Callable[A, R], ...)")
    signature = signature.replace("Union[Matrix[float64], Matrix[float32]]", "Matrix")
    signature = signature.replace("-> Union[list[float64], Matrix[float64]]", "-> as `values`")
    signature = signature.replace("(self, ", "(").replace("(self)", "()")
    return re.sub(r"^fn (.*) -> Task\[(.*)\]$", r"async fn \1 -> \2", signature)


def type_text(type_: SemanticType) -> str:
    if isinstance(type_, FunctionType):
        return f"Callable[{', '.join(map(str, (*type_.parameters, type_.returns)))}]"
    return str(type_)


def written(default: ASTNode) -> str:
    return f"'{default.value}'" if default.type == ASTType.STRING_LITERAL else str(default.value)


def standard_signatures(path: Path) -> list[str]:
    """Every function, method, and constant that a standard module exports, from its natives and its Sigil file."""
    signatures = []
    for function in standard_functions(f"std.{path.parent.name}.{path.stem}"):
        if not function.is_private_native and (signature := function.signature):
            defaults = signature.defaults or (None,) * len(signature.parameters)
            rows = zip(signature.parameter_names, signature.parameters, defaults, strict=True)
            parameters = ", ".join(
                f"{name}: {type_text(type_)}" + (f" = {written(default)}" if default else "")
                for name, type_, default in rows
            )
            generics = f"[{', '.join(function.type_parameters)}]" if function.type_parameters else ""
            signatures.append(f"fn {function.name}{generics}({parameters}) -> {signature.returns}")
    source = path.read_text()
    source = re.sub(r"^class .*?(?=^\S)", "", source, flags=re.MULTILINE | re.DOTALL)  # Not exported.
    signatures += re.findall(r"^(?:export|    pub) ((?:async )?fn .+):$", source, re.MULTILINE)
    signatures += re.findall(r"^export (const \w+: \w+)", source, re.MULTILINE)
    return [as_documented(signature) for signature in signatures]


@pytest.mark.parametrize(
    "path",
    sorted(path for path in (ROOT / "src/std").glob("*/*.sl") if path.stem not in ("core", "document", "test_tables")),
    ids=lambda path: path.stem,
)
def test_standard_library_reference_is_complete(path: Path):
    module = f"{path.parent.name}.{path.stem}"
    index = GUIDE / "std" / "README.md"
    match = re.search(rf"^\| \[`std\.{re.escape(module)}`\]\((.+?)\) \|", index.read_text(), re.MULTILINE)
    assert match, f"std.{module} is not in {index}"
    page = index.parent / match[1]
    if match[1].startswith("../"):
        return  # A module may have its reference in its guide page.
    text = page.read_text()
    blocks = " ".join(re.findall(r"^```text\n(.*?)^```", text, re.MULTILINE | re.DOTALL)).replace("\n    ", " ")
    documented = blocks.splitlines()
    for signature in standard_signatures(path):
        assert signature in [line.strip() for line in documented], f"{page}: {signature}"
    source = path.read_text()
    for name in re.findall(r"^export (?:record|class|protocol) (\w+)", source, re.MULTILINE):
        assert f"`{name}`" in text, f"{page}: {name}"


def test_the_page_of_http_names_all_of_it():
    """Its files are in a folder, and std.network.http and std.network.http_sync only pass on their names."""
    text = (GUIDE / "std/network/http.md").read_text()
    for module in ("http", "http_sync"):
        source = (ROOT / "src/std/network" / f"{module}.sl").read_text()
        for name in re.findall(r"\w+", " ".join(re.findall(r"^export (.+)$", source, re.MULTILINE))):
            assert name == "Message" or f"`{name}" in text, name


def test_chapter_pages_link_in_the_order_of_their_index():
    for index in GUIDE.glob("[0-9][0-9]-*/README.md"):
        pages = re.findall(r"\]\(([^)]+\.md)\) - \w+", index.read_text())
        assert {path.name for path in index.parent.glob("*.md")} == {*pages, "README.md"}, index
        for page, following in zip(pages, pages[1:], strict=False):
            assert re.search(
                rf"\| Next: \[[^\]]+\]\({re.escape(following)}\)$", (index.parent / page).read_text(), re.M
            )
            assert re.search(
                rf"^\[Previous: [^\]]+\]\({re.escape(page)}\) \|", (index.parent / following).read_text(), re.M
            )


def test_the_tests_of_the_memory_guarantees_exist():
    page = ROOT / "docs" / "development" / "memory-guarantees.md"
    named = re.findall(r"`(tests/\S+\.py)(?:::(\w+))?`", page.read_text())
    assert named
    for file, name in named:
        assert f"def {name}" in (ROOT / file).read_text(), f"{file}::{name}"


def options(parser: ArgumentParser) -> set[str]:
    return {name for action in parser._actions for name in action.option_strings} - {"-h", "--help"}


def test_tools_page_names_every_command_and_option():
    text = (GUIDE / "tools" / "README.md").read_text()
    sections = dict(re.findall(r"^## `?(.+?)`?\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL))
    [commands] = [action for action in sigil_parser()._actions if isinstance(action, _SubParsersAction)]
    assert set(commands.choices) == set(COMMANDS)
    for name, parser in [*commands.choices.items(), ("sigilc", sigilc_parser())]:
        section = sections.get(name) or sections.get(f"sigil {name}") or sections["Dependencies"]
        assert name in section, name
        if "(#build-options)" in section:
            section += sections["Build options"]
        # An option can have its value in its name, as `--verify=remove`.
        named = {*re.findall(r"--[a-z-]+", section), *re.findall(r"--[a-z-]+=[a-z]+", section)}
        assert options(parser) <= named, name


def test_every_guide_page_is_in_the_table_of_contents():
    contents = GUIDE / "README.md"
    assert {*GUIDE.rglob("*.md")} - linked(contents, contents.read_text()) == {contents}
