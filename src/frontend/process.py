"""Read source snapshots through the Sigil frontend without writing input files."""

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.frontend.ast import TOKEN_KINDS, decode, decode_program
from src.lexer import Token
from src.lexer.rules import TYPE_LEXEMES
from src.lexer.token import TokenLiteral
from src.module_graph import ModuleGraph
from src.parser.schema import ASTNode, ParserError

PARSE_SCHEMAS = {"sigil-native-parse/1", "sigil-native-parse/2"}


class NativeFrontendError(RuntimeError):
    """The native frontend process could not provide a valid response."""


@dataclass(slots=True)
class ParsedSource:
    tokens: list[Token]
    ast: dict[str, Any] | None
    errors: list[SyntaxError | ParserError]


def read_diagnostics(filename: str, packet: str) -> list[SyntaxError | ParserError]:
    errors: list[SyntaxError | ParserError] = []
    for row in packet.split("\n"):
        kind, _, data = row.partition("\t")
        if not data:
            continue
        if kind in {"LEX", "LEX_INDENT"}:
            row, column, message = data.split("\t", 2)
            lexer_error = IndentationError if kind == "LEX_INDENT" else SyntaxError
            errors.append(lexer_error(message, (filename, int(row), int(column), None)))
        elif kind == "PARSE_SPAN":
            row, column, end, code, payload = data.split("\t", 4)
            message, _, advice = payload.partition("\t")
            error = ParserError(decode(message), line=int(row) or None, column=int(column) or None, code=code or None)
            if advice:
                error.help = decode(advice)
            if int(end) > 0:
                error.end_line, error.end_column = error.line, int(end)
            errors.append(error)
        elif kind == "PARSE":
            row, column, code, message = data.split("\t", 3)
            errors.append(ParserError(message, line=int(row) or None, column=int(column) or None, code=code or None))
        else:
            raise ValueError(f"Unknown diagnostic kind {kind!r}")
    return errors


def read_tokens(filename: str, packet: str, allowed: bool) -> tuple[list[Token], str]:
    token_count, _, rows = packet.partition("\n")
    count = int(token_count)
    if count < 0 or not allowed and count:
        raise ValueError("Invalid token count")
    parts = rows.split("\n", count)
    if len(parts) != count + 1:
        raise ValueError("Incomplete token packet")
    tokens = []
    for part in parts[:-1]:
        kind, spelling, line, column, end = part.split("\t")
        text = decode(spelling)
        token_type = TokenLiteral.STRING if kind == "TEMPLATE_TEXT" else TOKEN_KINDS[kind]
        # Some annotation and literal members share a wire name and compare equal.
        # A quoted literal spans its delimiters, even when its body is "string".
        if kind in {"STRING", "BYTE", "CHAR", "COMPLEX", "ELLIPSIS"} and int(end) - int(column) == len(text):
            annotation = TYPE_LEXEMES.get(text)
            if annotation == kind:
                token_type = annotation
        tokens.append(Token(filename, int(line), int(column), token_type, text, int(end)))
    return tokens, parts[-1]


@dataclass(slots=True)
class NativeFrontend:
    executable: Path
    sources: dict[Path, bytes] = field(default_factory=dict, init=False)
    nodes: dict[Path, dict[tuple[Any, ...], list[ASTNode]]] = field(default_factory=dict, init=False)

    @classmethod
    def configured(cls) -> "NativeFrontend | None":
        executable = os.environ.get("SIGIL_NATIVE_FRONTEND")
        return cls(Path(executable)) if executable else None

    def lex(self, filename: str, source: bytes) -> list[Token]:
        reply = self.run("parse-wire", ["lex"], source, filename)
        try:
            schema, _, packet = reply.stdout.decode("utf-8").partition("\n")
            if schema not in PARSE_SCHEMAS or reply.returncode not in (0, 1):
                raise ValueError(reply.stderr.decode("utf-8", errors="replace").strip() or schema)
            tokens, tail = read_tokens(filename, packet, allowed=reply.returncode == 0)
            if reply.returncode == 1:
                errors = read_diagnostics(filename, tail)
                if not errors:
                    raise ValueError("Missing lexer diagnostics")
                raise ExceptionGroup("Lexing errors occurred", errors)
            if tail:
                raise ValueError("Unexpected content after tokens")
            return tokens
        except (ValueError, KeyError, IndexError) as error:
            raise NativeFrontendError(f"Could not decode lexer response for '{filename}': {error}") from error

    def parse(self, filename: str, source: bytes, *, tokens: bool = False, path: Path | None = None) -> ParsedSource:
        reply = self.run("parse-wire", ["tokens" if tokens else "ast"], source, filename)

        try:
            response = reply.stdout.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise NativeFrontendError(
                f"Invalid UTF-8 in parser response for '{filename}' at byte {error.start}"
            ) from error
        schema, _, packet = response.partition("\n")
        if schema not in PARSE_SCHEMAS or reply.returncode not in (0, 1):
            reason = reply.stderr.decode("utf-8", errors="replace").strip() or schema
            raise NativeFrontendError(f"Invalid frontend response for '{filename}': {reason}")
        try:
            token_list, payload = read_tokens(filename, packet, allowed=tokens)
            if reply.returncode == 1:
                diagnostics = read_diagnostics(filename, payload)
                if not diagnostics:
                    raise ValueError("Missing frontend diagnostics")
                return ParsedSource(token_list, None, diagnostics)
            nodes: dict[tuple[Any, ...], list[ASTNode]] | None = {} if path is not None else None
            echoed_source, ast = decode_program(filename, payload, nodes)
            if echoed_source != source:
                raise ValueError("Source bytes do not match the parsed input")
            if path is not None and nodes is not None:
                self.sources[path] = source
                self.nodes[path] = nodes
            return ParsedSource(token_list, ast, [])
        except (ValueError, KeyError, IndexError) as error:
            raise NativeFrontendError(f"Could not decode frontend response for '{filename}': {error}") from error

    def parse_dependency(self, path: Path, source: bytes, filename: str) -> dict[str, Any]:
        return self.require_ast(filename, self.parse(filename, source, path=path))

    def parse_generated(self, filename: str, lines: list[str]) -> dict[str, Any]:
        source = "".join(line + "\n" for line in lines).encode("utf-8")
        return self.require_ast(filename, self.parse(filename, source))

    @staticmethod
    def require_ast(filename: str, parsed: ParsedSource) -> dict[str, Any]:
        if parsed.errors:
            stage = "Lexing" if isinstance(parsed.errors[0], SyntaxError) else "Parsing"
            raise ExceptionGroup(f"{stage} errors occurred", parsed.errors)
        assert parsed.ast is not None
        return parsed.ast

    def run(self, mode: str, args: list[str], source: bytes, filename: str) -> subprocess.CompletedProcess[bytes]:
        try:
            return subprocess.run(
                [self.executable, mode, *args], input=source, capture_output=True, timeout=45, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise NativeFrontendError(f"Could not run frontend for '{filename}': {error}") from error

    def analyze(self, graph: ModuleGraph, *, check: bool, library: bool = False) -> dict[str, Any]:
        from src.analyzer.core_protocols import CORE_MODULE
        from src.frontend.analysis.metadata import native_codegen_analyses
        from src.frontend.analysis.packet import (
            MATRIX_MODULE,
            NATIVE_SCHEMA,
            matrix_error_source,
            native_tables,
            require_no_checks,
            uses_only_matrix_error,
        )

        core = Path(__file__).resolve().parents[1].joinpath(*CORE_MODULE.split(".")).with_suffix(".sl")
        request = [NATIVE_SCHEMA, core.read_bytes().hex()]
        matrix_prelude = uses_only_matrix_error(graph)
        for name in graph.initialization_order:
            unit = graph.modules[name]
            source = self.sources[unit.path]
            if matrix_prelude and name == MATRIX_MODULE:
                source = matrix_error_source(unit, source)
            request.append(f"{name}\t{source.hex()}")
        reply = self.run(
            "semantic-wire", ["-"], "\n".join(request).encode("utf-8"), graph.modules[graph.root_name].filename
        )
        if reply.returncode:
            reason = reply.stderr or reply.stdout
            raise NativeFrontendError(reason.decode("utf-8", errors="replace").strip())
        try:
            tables = native_tables(graph, reply.stdout.decode("utf-8"))
            if library and not check:
                # SEP-069 applies to resolved process calls regardless of aliases.
                # Check the packet before constructing llvmlite-specific metadata.
                services = {"wait_for_stop", "finish_within"}
                for table in tables.values():
                    for key, _, owner, method, *_ in table["nodes"]:
                        if key[0] == "CallExpression" and owner == "std.system.process" and method in services:
                            raise NativeFrontendError(
                                f"a library for C cannot call process.{method}: "
                                "the signals and the end belong to the C program."
                            )
            if check:
                return {}
            require_no_checks(graph)
            return native_codegen_analyses(graph, tables, self.nodes)
        except (ValueError, KeyError, IndexError) as error:
            raise NativeFrontendError(f"Invalid response from native semantic analyzer: {error}") from error
