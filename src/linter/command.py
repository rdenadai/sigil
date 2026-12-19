"""`sigil lint`: run the lint rules over files and folders, report the findings, and apply the safe fixes."""

from __future__ import annotations

import sys
from pathlib import Path

from src import diagnostics
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.cli.project import PROJECT_FILE, find_project, source_files
from src.lexer import Lexer
from src.linter.config import LintConfig, parse_config, suppressions
from src.linter.fix import fix_imports, write_atomically
from src.linter.rules import LintDiagnostic
from src.linter.scopes import name_findings
from src.linter.structure import structure_findings
from src.main import MAX_INPUT_BYTES
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph, read_module_bytes
from src.parser import Parser
from src.parser.schema import ParserError

_COMPILE_ERRORS = (SemanticError, TypeMismatchError, ParserError, SyntaxError)


def run_lint(paths: list[Path], *, output_format: str = "text", fix: bool = False) -> int:
    """Lint every target; return 1 when a file does not compile, a config is invalid, or a denied rule fires."""
    linter = _Linter(fix=fix)
    targets = paths or [Path(".")]
    for path in _targets(targets):
        linter.lint(path)
    if output_format == "json":
        envelope_file = str(targets[0]) if len(targets) == 1 else None
        diagnostics.emit(linter.reported, file=envelope_file, out=sys.stdout)
    else:
        sys.stdout.write("".join(linter.rendered))
    return linter.status


def _targets(paths: list[Path]) -> list[Path]:
    found: list[Path] = []
    for path in paths:
        if path.is_dir() and not path.is_symlink():
            found.extend(source_files(path))
        else:
            found.append(path)
    return found


def lint_source(source: str, display: str, source_path: Path, config: LintConfig) -> list[BaseException]:
    """Return the compile errors of one source, or, when it compiles, its lint findings at their levels.

    The analyzer runs once, on its own parse, so the rules see the AST as written.
    """
    lines = source.splitlines()
    errors: list[BaseException] = []
    try:
        tokens = Lexer(filename=display, lines=lines).tokenize()
        project = find_project(source_path)
        graph = load_module_graph(
            source_path,
            Parser(tokens, lines).parse(),
            MAX_INPUT_BYTES,
            entry_size=len(source.encode("utf-8")),
            root=project.root if project is not None else None,
            entry_filename=display,
        )
        analyze_module_graph(graph)
        program = Parser(tokens, lines).parse()["body"]
    except* _COMPILE_ERRORS as group:
        errors.extend(group.exceptions)
    if errors:
        return errors
    allowed = suppressions(lines)
    findings: list[LintDiagnostic] = []
    for finding in [*name_findings(program, lines), *structure_findings(program, lines)]:
        level = config.level(finding.rule)
        if level == "allow" or (finding.rule in allowed.get(finding.line or 0, ())):
            continue
        finding.severity = "error" if level == "deny" else "warning"
        finding.filename = display
        findings.append(finding)
    findings.sort(key=lambda finding: (finding.line or 0, finding.column or 0))
    return [*findings]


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
        source = self.read(path)
        if source is None:
            return
        source_path = path.parent.resolve() / path.name
        config = self.config(source_path, display)
        if config is None:
            return
        problems = lint_source(source, display, source_path, config)
        if self.fix:
            fixed_source, fixed = fix_imports(source, [p for p in problems if isinstance(p, LintDiagnostic)])
            if fixed:
                try:
                    write_atomically(path, fixed_source)
                except OSError as error:
                    self.error(f"cannot write '{display}': {error}")
                else:
                    source = fixed_source
                    problems = [problem for problem in problems if all(problem is not done for done in fixed)]
        if any(not isinstance(problem, LintDiagnostic) for problem in problems):
            self.rendered.append(f"{display}: not linted; it does not compile\n")
        if problems:
            self.report(problems, display, source)

    def read(self, path: Path) -> str | None:
        problem = None
        if path.is_symlink():
            problem = f"refusing to follow symlink '{path}'."
        elif not path.exists():
            problem = f"File '{path}' not found."
        elif path.suffix.lower() != ".sl":
            problem = f"'{path}' is not a .sl file."
        elif not path.is_file():
            problem = f"'{path}' is not a regular file."
        if problem is None:
            folder = path.parent.resolve()
            try:
                return read_module_bytes(folder, folder / path.name, MAX_INPUT_BYTES).decode("utf-8")
            except OverflowError:
                problem = f"'{path}' exceeds the {MAX_INPUT_BYTES}-byte size limit."
            except (OSError, UnicodeError) as error:
                problem = f"cannot read '{path}': {error}"
        self.error(problem)
        return None


def _flatten(problems: list[BaseException]) -> list[BaseException]:
    flat: list[BaseException] = []
    for problem in problems:
        if isinstance(problem, BaseExceptionGroup):
            flat.extend(_flatten(list(problem.exceptions)))
        else:
            flat.append(problem)
    return flat
