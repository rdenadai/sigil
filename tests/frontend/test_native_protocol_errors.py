"""Keep source diagnostics distinct from incomplete analysis and malformed native replies."""

from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest

from src.analyzer.schema import SemanticError
from src.frontend.analysis.packet import NATIVE_SCHEMA, NativeUnsupported, native_tables
from src.frontend.analysis.prelude import native_prelude_protocols
from src.frontend.analysis.types import wire_type
from src.frontend.process import NativeFrontend, NativeFrontendError


@pytest.mark.parametrize("unsupported_first", [True, False])
def test_semantic_errors_take_priority_over_unsupported_features(unsupported_first: bool) -> None:
    graph = SimpleNamespace(initialization_order=["main"], modules={"main": SimpleNamespace(filename="main.sl")})
    records = ["UNSUPPORTED\t9\t2", "SEMANTIC\t3\t7\tE0304\t626164\t\t\t10"]
    if not unsupported_first:
        records.reverse()
    packet = "\n".join([NATIVE_SCHEMA, "MODULE\tmain", *records, "END"])
    with pytest.raises(ExceptionGroup) as caught:
        native_tables(graph, packet)
    (error,) = caught.value.exceptions
    assert isinstance(error, SemanticError)
    assert (error.code, error.line, error.column, error.filename) == ("E0304", 3, 7, "main.sl")


def test_unsupported_without_error_still_fails_closed() -> None:
    graph = SimpleNamespace(initialization_order=["main"], modules={"main": SimpleNamespace(filename="main.sl")})
    with pytest.raises(NativeUnsupported, match="main.sl:9:2"):
        native_tables(graph, f"{NATIVE_SCHEMA}\nMODULE\tmain\nUNSUPPORTED\t9\t2\nEND")


def test_parse_invalid_utf8_reports_input_and_offset(monkeypatch: pytest.MonkeyPatch) -> None:
    frontend = NativeFrontend(Path("unused"))
    monkeypatch.setattr(NativeFrontend, "run", lambda *_: CompletedProcess([], 0, b"abc" + bytes([255]), b""))
    with pytest.raises(NativeFrontendError, match="Invalid UTF-8 in parser response for 'file.sl' at byte 3"):
        frontend.parse("file.sl", b"")


@pytest.mark.parametrize("name", ["Callable[]", "Lambda[]", "fn:f[]"])
def test_callable_descriptor_requires_a_return_type(name: str) -> None:
    with pytest.raises(ValueError, match="missing return type"):
        wire_type(name, {})


def test_protocol_descriptor_requires_qualified_name() -> None:
    table = {"protocols": {"Foo": {"parameters": ()}}, "prelude_protocols": {"Foo"}}
    with pytest.raises(ValueError, match="qualified prelude protocol"):
        native_prelude_protocols({"main": table}, {}, {})
