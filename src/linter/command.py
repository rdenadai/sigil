"""`sigil lint`: run the lint rules over files and folders, report the findings, and apply the safe fixes."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from src import diagnostics
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.cli.project import PROJECT_FILE, find_project
from src.cli.sources import SourceError, read_source, replace_source, source_targets
from src.lexer import Lexer
from src.linter.config import LintConfig, parse_config, suppressions
from src.linter.cycles import cycle_findings
from src.linter.fix import fix_calls, fix_imports
from src.linter.rules import COMPTIME_CANDIDATE, PURE_CANDIDATE, LintDiagnostic
from src.linter.scopes import mark_variants, name_findings
from src.linter.recursion import recursion_findings
from src.linter.structure import server_print_findings, sql_findings, structure_findings
from src.main import MAX_INPUT_BYTES
from src.packages import load_packages
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser
from src.parser.schema import ASTNode, ParserError

if TYPE_CHECKING:
    from src.comptime.calls import KnownCall

_COMPILE_ERRORS = (SemanticError, TypeMismatchError, ParserError, SyntaxError)


def run_lint(paths: list[Path], *, output_format: str = "text", fix: bool = False) -> int:
    """Lint every target; return 1 when a file does not compile, a config is invalid, or a denied rule fires."""
    linter = _Linter(fix=fix)
    targets = paths or [Path(".")]
    for path in source_targets(targets):
        linter.lint(path)
    if output_format == "json":
        envelope_file = str(targets[0]) if len(targets) == 1 else None
        diagnostics.emit(linter.reported, file=envelope_file, out=sys.stdout)
    else:
        sys.stdout.write("".join(linter.rendered))
    return linter.status


def lint_source(source: str, display: str, source_path: Path, config: LintConfig) -> list[BaseException]:
    """Return the compile errors of one source, or, when it compiles, its lint findings at their levels.

    The analyzer runs once, on its own parse, so the rules see the AST as written.
    """
    from src.comptime.calls import KnownCalls  # It reads the names of a module with the code of this package.

    lines = source.splitlines()
    errors: list[BaseException] = []
    try:
        tokens = Lexer(filename=display, lines=lines).tokenize()
        project = find_project(source_path)
        analyzed = Parser(tokens, lines).parse()
        graph = load_module_graph(
            source_path,
            analyzed,
            MAX_INPUT_BYTES,
            entry_size=len(source.encode("utf-8")),
            root=project.root if project is not None else None,
            entry_filename=display,
            packages=load_packages(source_path, project, source),
        )
        # The analysis rewrites the tree that the rule reads again.
        known_calls = KnownCalls(graph) if config.level(COMPTIME_CANDIDATE.name) != "allow" else None
        analyses = analyze_module_graph(graph)
        tree = Parser(tokens, lines).parse()
        mark_variants(tree, analyzed)
        program = tree["body"]
    except* _COMPILE_ERRORS as group:
        errors.extend(group.exceptions)
    if errors:
        return errors
    allowed = suppressions(lines)
    found = [*name_findings(program, lines), *structure_findings(program, lines), *sql_findings(analyzed["body"])]
    found += recursion_findings(analyzed["body"])
    found += server_print_findings(analyzed["body"])
    found += cycle_findings(analyzed["body"], analyses[graph.root_name]["node_types"])
    if config.level(PURE_CANDIDATE.name) != "allow":
        found += [pure_candidate(node) for node in analyses[graph.root_name]["purity"].candidates()]
    if known_calls is not None:
        calls = known_calls.find(analyses)
        found += [comptime_candidate(call) for call in calls if call.repeated and call.module == graph.root_name]
    findings: list[LintDiagnostic] = []
    for finding in found:
        level = config.level(finding.rule)
        if level == "allow" or (finding.rule in allowed.get(finding.line or 0, ())):
            continue
        finding.severity = "error" if level == "deny" else "warning"
        finding.filename = display
        findings.append(finding)
    findings.sort(key=lambda finding: (finding.line or 0, finding.column or 0))
    return [*findings]


def pure_candidate(node: ASTNode) -> LintDiagnostic:
    token = node.token
    function = getattr(node.value, "fn", node.value)
    line, column = (token.line, token.column) if token is not None else (None, None)
    end_column = token.end_column if token is not None else None
    return LintDiagnostic(
        f"'{function.name}' has no effects; declare it `pure fn`", PURE_CANDIDATE, line, column, end_column
    )


def comptime_candidate(call: KnownCall) -> LintDiagnostic:
    token = call.node.token
    line, column, end_column = (token.line, token.column, token.end_column) if token else (None, None, None)
    return LintDiagnostic(
        "this call can run at compile time",
        COMPTIME_CANDIDATE,
        line,
        column,
        end_column,
        help=f"write `comptime {call.name}(...)`",
    )


class _Linter:
    def __init__(self, *, fix: bool) -> None:
        self.fix = fix
        self.status = 0
        self.reported: list[BaseException] = []
        self.rendered: list[str] = []
        self.configs: dict[Path | None, LintConfig] = {}

    def report(self, problems: list[BaseException], display: str, source: str | None) -> None:
        for problem in _flatten(problems):
            if not getattr(problem, "filename", None):
                problem.filename = display  # type: ignore[attr-defined]
            if not isinstance(problem, LintDiagnostic) or problem.severity == "error":
                self.status = 1
        self.reported.extend(problems)
        self.rendered.append(diagnostics.render_text(problems, file=display, source=source))

    def error(self, message: str) -> None:
        print(f"Error: {message}", file=sys.stderr)
        self.status = 1

    def config(self, source_path: Path, display: str) -> LintConfig | None:
        try:
            project = find_project(source_path)
        except SemanticError as error:
            self.report([error], display, None)
            return None
        root = project.root if project is not None else None
        if root in self.configs:
            return self.configs[root]
        config = LintConfig()
        if root is not None:
            manifest = root / PROJECT_FILE
            text = manifest.read_bytes().decode("utf-8")
            config, errors = parse_config(text, str(manifest))
            if errors:
                self.report(list(errors), str(manifest), text)
        self.configs[root] = config
        return config

    def lint(self, path: Path) -> None:
        display = str(path)
        try:
            source = read_source(path)
        except SourceError as error:
            self.error(str(error))
            return
        source_path = path.parent.resolve() / path.name
        config = self.config(source_path, display)
        if config is None:
            return
        try:
            problems = lint_source(source, display, source_path, config)
            if self.fix:
                source, problems = self.apply_fix(path, source, source_path, config, problems)
        except Exception as error:
            # A compiler or linter bug in one file must not lose the report of the others.
            self.error(f"internal error while linting '{display}': {error!r}")
            return
        if any(not isinstance(problem, LintDiagnostic) for problem in problems):
            self.rendered.append(f"{display}: not linted; it does not compile\n")
        if problems:
            self.report(problems, display, source)

    def apply_fix(
        self, path: Path, source: str, source_path: Path, config: LintConfig, problems: list[BaseException]
    ) -> tuple[str, list[BaseException]]:
        """Rewrite `path` with the fixes; return its source and the problems left to report."""
        findings = [p for p in problems if isinstance(p, LintDiagnostic)]
        # The calls first: a removed import name can move them.
        fixed_source, fixed = fix_calls(source, findings)
        fixed_source, fixed_imports = fix_imports(fixed_source, findings)
        fixed += fixed_imports
        if not fixed:
            return source, problems
        # A fix that a false finding drove must not break the program: the result has to compile.
        if any(
            not isinstance(problem, LintDiagnostic)
            for problem in lint_source(fixed_source, str(path), source_path, config)
        ):
            return source, problems
        try:
            replace_source(path, fixed_source)
        except OSError as error:
            self.error(f"cannot write '{path}': {error}")
            return source, problems
        return fixed_source, [problem for problem in problems if all(problem is not done for done in fixed)]


def _flatten(problems: list[BaseException]) -> list[BaseException]:
    flat: list[BaseException] = []
    for problem in problems:
        if isinstance(problem, BaseExceptionGroup):
            flat.extend(_flatten(list(problem.exceptions)))
        else:
            flat.append(problem)
    return flat
