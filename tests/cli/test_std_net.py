"""Imports, types, lowering, and linking of `std.network.net`.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from llvmlite import binding

from src.runtime_sources import runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.network.net as net\nfrom std.network.net import NetError, TcpListener, TcpStream\n\n"
SYNC = "fn main() -> None:\n    print(1)\n"
OPAQUE = "TcpStream is an opaque type: it cannot be constructed or used as a value"


def using(*lines: str) -> str:
    """Return a program with the lines in a function that has two streams and a listener."""
    body = "".join(f"    {line}\n" for line in lines)
    return f"{IMPORTS}fn use(stream: TcpStream, other: TcpStream, listener: TcpListener) -> None:\n{body}\n{SYNC}"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        using(
            "let addresses: Task[Result[list[string], NetError]] = net.resolve(host='h')",
            "let connected: Task[Result[TcpStream, NetError]] = net.connect(host='h', port=80)",
            "let data: Task[Result[Option[list[byte]], NetError]] = net.read(stream=stream, count=10)",
            "let part: Task[Result[list[byte], NetError]] = net.read_exact(stream=stream, count=10)",
            "let written: Task[Result[None, NetError]] = net.write(stream=stream, data=[byte(1)])",
            "let closed: Task[Result[None, NetError]] = net.close(stream=stream)",
            "let closing: Callable[TcpStream, Task[Result[None, NetError]]] = net.close",
            "let listening: Task[Result[TcpListener, NetError]] = net.listen(host='h', port=80)",
            "let shared: Task[Result[TcpListener, NetError]] = net.listen('h', 80, shared=true)",
            "let secure: Task[Result[TcpStream, NetError]] = net.connect('h', 443, tls=true, trust='ca.pem')",
            "let serving = net.listen('h', 443, shared=true, certificate='cert.pem', key='key.pem')",
            "let accepted: Task[Result[TcpStream, NetError]] = net.accept(listener=listener)",
            "let port: int32 = net.port(listener=listener)",
            "let address: net.Address = net.peer(stream=stream)",
            "let client: tuple[string, int32] = (address.host, address.port)",
            "let stopped: None = net.stop(listener=listener)",
            "let stopping: Callable[TcpListener, None] = net.stop",
            "let busy = [net.NetReason.AddressInUse, net.NetReason.PermissionDenied, net.NetReason.TlsFailed]",
            "let error = NetError { reason: net.NetReason.Closed, message: 'done' }",
            "print(error.reason)",
        ),
    )


def test_a_stream_is_held_and_passed_like_any_value(tmp_path: Path) -> None:
    source = (
        f"{IMPORTS}record Box:\n    stream: TcpStream\n\n"
        "class Client:\n    stream: TcpStream\n\n"
        "    fn new(stream: TcpStream) -> None:\n        self.stream = stream\n\n"
        "fn first[T](items: list[T]) -> T:\n    return items.get(0)\n\n"
        "fn use(stream: TcpStream, mixed: Union[TcpStream, int32], maybe: Option[TcpStream]) -> None:\n"
        "    let named = {'a': stream}\n"
        "    let pair: tuple[TcpStream, int32] = (stream, 1)\n"
        "    let fixed: array[TcpStream, 1] = ![stream]\n"
        "    let result: Result[TcpStream, NetError] = Ok(first([stream]))\n"
        "    let held = [Box { stream: stream }.stream, Client(stream).stream, named.get('a', stream)]\n"
        "    let close = lambda data: list[byte] -> Task[Result[None, NetError]] => net.write(stream, data)\n"
        "    if mixed is TcpStream:\n        cancel(net.close(mixed))\n"
        "    if maybe is TcpStream:\n        cancel(net.close(maybe))\n\n"
    )
    analyze(tmp_path, source + SYNC)


@pytest.mark.parametrize(
    "name", ["accept_all", "peer_host", "append_bytes", "set_timeout", "sigil_net_connect", "TCP_STREAM"]
)
def test_names_that_std_net_does_not_have_are_reported_like_any_other(tmp_path: Path, name: str) -> None:
    imported = errors(tmp_path, f"from std.network.net import {name}\n\n{SYNC}")
    assert f"Unknown symbol '{name}' in module 'std.network.net'" in imported
    member = errors(tmp_path, f"import std.network.net as net\n\nfn main() -> None:\n    let x = net.{name}('a')\n")
    assert f"Unknown member '{name}' on module 'std.network.net'" in member


@pytest.mark.parametrize(
    "use",
    [
        "TcpStream()",
        "TcpStream { fd: 1 }",
        "net.TcpStream()",
        "TcpStream",
        "net.TcpStream",
        "[TcpStream]",
        "net.close(TcpStream)",
    ],
)
def test_a_stream_cannot_be_constructed_and_its_type_is_not_a_value(tmp_path: Path, use: str) -> None:
    assert OPAQUE in errors(tmp_path, using(f"let made = {use}"))


def test_an_alias_of_the_type_stays_opaque(tmp_path: Path) -> None:
    source = "from std.network.net import TcpStream as Conn\n\nfn use(a: Conn) -> None:\n    let b = Conn()\n\n"
    assert OPAQUE in errors(tmp_path, source + SYNC)
    reexported = errors(
        tmp_path,
        "from lib import TcpStream\n\nfn main() -> None:\n    let b = TcpStream()\n",
        lib="from std.network.net import TcpStream\nexport TcpStream\n",
    )
    assert OPAQUE in reexported


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("print(stream.fd)", "Type 'TcpStream' has no members"),
        ("stream.fd := 1", "Type 'TcpStream' has no members"),
        ("stream.close()", "Type 'TcpStream' has no members"),
        ("TcpStream.open()", "Type 'TcpStream' has no members"),
        ("print(stream == other)", "TcpStream values have no =="),
        ("print(stream != other)", "TcpStream values have no =="),
        ("print([stream] == [other])", "TcpStream values have no =="),
        ("print((stream, 1) == (other, 1))", "TcpStream values have no =="),
        ("print(stream in [other])", "TcpStream values have no =="),
        ("print([stream].contains(other))", "TcpStream values have no =="),
        ("print(any(stream, other) == stream)", "TcpStream values have no =="),
        ("assert stream == other", "TcpStream values have no =="),
        ("print(same(stream, other))", "TcpStream values have no =="),
        ("print(stream < other)", "Cannot compare TcpStream with TcpStream"),
        ("print(stream is other)", "Cannot compare identity of TcpStream with TcpStream"),
        ("print(stream is TcpStream)", "Type test requires a union, Option or protocol subject, got TcpStream"),
        ("print(stream)", "print does not support argument type 'TcpStream'"),
        ("print([stream])", "print does not support argument type 'list[TcpStream]'"),
        ("print(`{stream}`)", "string interpolation does not support value type TcpStream"),
        ("let text: Stringable = stream", "Type 'TcpStream' does not conform to protocol 'Stringable'"),
        ("let seen = {stream}", "Set element type 'TcpStream' is not hashable"),
        ("let seen: set[TcpStream] = {}", "Set element type 'TcpStream' is not hashable"),
        ("let names = {stream: 1}", "Map key type 'TcpStream' is not hashable"),
        ("let names: map[TcpStream, int32] = {}", "Map key type 'TcpStream' is not hashable"),
        ("print(int32(stream))", "Cannot cast TcpStream to int32"),
        ("print(string(stream))", "Cannot cast TcpStream to string"),
        ("print(len(stream))", "len does not support argument type TcpStream"),
        ("let typed: TcpStream[int32] = stream", "'TcpStream' is not a generic type"),
        ("net.close(stream)", "Task is discarded without running"),
        ("net.accept(listener)", "Task is discarded without running"),
        ("let made = TcpListener()", "TcpListener is an opaque type: it cannot be constructed or used as a value"),
        ("print(listener.port)", "Type 'TcpListener' has no members"),
        ("print(listener == listener)", "TcpListener values have no =="),
        ("print(listener)", "print does not support argument type 'TcpListener'"),
        ("let names = {listener: 1}", "Map key type 'TcpListener' is not hashable"),
        ("cancel(net.close(listener))", "Argument 1 expects TcpStream"),
        ("net.stop(stream)", "Argument 1 expects TcpListener"),
        ("cancel(net.listen('h', 80, 1))", "Argument 3 expects bool"),
        ("cancel(net.connect('h', 80, 'ca.pem'))", "Argument 3 expects bool"),
        ("cancel(net.connect('h', 80, tls=true, trust=true))", "Argument 4 expects string"),
        ("cancel(net.connect('h', 80, tls=true, verify=false))", "Unknown argument 'verify'"),
    ],
)
def test_operations_that_a_handle_does_not_have_are_rejected(tmp_path: Path, statement: str, message: str) -> None:
    same = "fn same[T](a: T, b: T) -> bool:\n    return a == b\n\n"
    assert message in errors(tmp_path, using(statement) + "\n" + same)


@pytest.mark.parametrize(
    ("declaration", "message"),
    [
        ("class Client(TcpStream):\n    count: int32\n", "Unknown base class 'TcpStream'"),
        ("fn use[T: TcpStream](value: T) -> None:\n    print(1)\n", "Unknown protocol bound 'TcpStream'"),
        ("record TcpStream:\n    fd: int32\n", "Record 'TcpStream' already declared"),
        (
            "extern 'C' fn use(stream: TcpStream) -> int32:\n    return 1\n",
            "Parameter 'stream' of type TcpStream cannot cross the C boundary",
        ),
        (
            "record Box:\n    s: TcpStream\n\nfn use(a: Box, b: Box) -> None:\n    print(a == b)\n",
            "TcpStream values have no ==",
        ),
    ],
)
def test_declarations_cannot_extend_replace_or_compare_the_type(tmp_path: Path, declaration: str, message: str) -> None:
    assert message in errors(tmp_path, f"{IMPORTS}{declaration}\n{SYNC}")


def test_the_type_needs_its_import(tmp_path: Path) -> None:
    assert "Unknown type 'TcpStream'" in errors(tmp_path, "fn use(a: TcpStream) -> None:\n    print(1)\n\n" + SYNC)


def test_a_local_record_of_the_same_name_is_another_type(tmp_path: Path) -> None:
    source = "import std.network.net as net\n\nrecord TcpStream:\n    fd: int32\n\nfn main() -> None:\n    let s = TcpStream { fd: 1 }\n"
    analyze(tmp_path, source)
    assert "Argument 1 expects TcpStream" in errors(tmp_path, source + "    cancel(net.close(s))\n")


MAIN = "async fn main() -> Result[None, {error}]:\n    return Err({error} {{ reason: {reason}, message: 'm' }})\n"


def test_async_main_reports_the_error_record_of_std_net(tmp_path: Path) -> None:
    graph, analyses = analyze(
        tmp_path,
        "from std.network.net import NetError as Failure, NetReason\n\n"
        + MAIN.format(error="Failure", reason="NetReason.Closed"),
    )
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    llvm_module.verify()
    assert "call void @sigil_std_error_report(" in str(llvm_module.get_function("main"))
    assert 'c"net\\00"' in str(llvm_module)


def test_async_main_matches_the_error_by_its_module(tmp_path: Path) -> None:
    local = "record NetError:\n    reason: string\n    message: string\n\n"
    assert "async main must return" in errors(tmp_path, local + MAIN.format(error="NetError", reason="'r'"))
    imported = errors(
        tmp_path, "from lib import NetError\n\n" + MAIN.format(error="NetError", reason="'r'"), lib="export " + local
    )
    assert "async main must return" in imported


def test_natives_lower_to_the_runtime(tmp_path: Path) -> None:
    graph, analyses = analyze(
        tmp_path,
        using(
            "let alias = stream",
            "cancel(net.resolve('h'))",
            "cancel(net.connect('h', 80))",
            "cancel(net.read(alias, 10))",
            "cancel(net.write(alias, [byte(1)]))",
            "cancel(net.close(alias))",
            "cancel(net.listen('h', 80))",
            "cancel(net.accept(listener))",
            "let port = net.port(listener)",
            "net.stop(listener)",
        ),
    )
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyses))
    llvm_module.verify()
    ir_text = str(llvm_module)
    assert re.search(r"call ptr @sigil_net_connect\(ptr \S+, i32 80, i1 false, ptr \S+\)", ir_text)
    assert re.search(r"call ptr @sigil_stream_write\(ptr \S+, ptr \S+\)", ir_text)
    assert re.search(r"call ptr @sigil_stream_close\(ptr \S+\)", ir_text)
    assert re.search(r"call ptr @sigil_net_listen\(ptr \S+, i32 80, i1 false, ptr \S+, ptr \S+\)", ir_text)
    assert re.search(r"call ptr @sigil_listener_accept\(ptr \S+\)", ir_text)
    assert re.search(r"call i32 @sigil_listener_port\(ptr \S+\)", ir_text)
    assert re.search(r"call void @sigil_listener_stop\(ptr \S+\)", ir_text)
    # A native whose result holds a list also gets the descriptor of its elements.
    for call, element in ((r"net_resolve\(ptr \S+", "string"), (r"stream_read\(ptr \S+, i32 10", "byte")):
        found = re.search(rf"@sigil_{call}, ptr (\S+)\)", ir_text)
        assert found is not None
        assert re.search(rf"{re.escape(found[1])} = bitcast \S+ @\.sigil\.typeops\.{element}", ir_text)
    assert "call void @sigil_stream_retain(" in ir_text
    assert "call void @sigil_stream_release(" in ir_text


@pytest.mark.parametrize(
    ("source", "linked"),
    [
        (
            "from std.network.net import TcpStream\n\nfn keep(stream: TcpStream) -> TcpStream:\n    return stream\n\n"
            + SYNC,
            True,
        ),
        ("import net\n\n" + SYNC, False),
    ],
    ids=["std.network.net", "local net.sl"],
)
def test_std_net_links_libuv_without_an_async_entry(tmp_path: Path, source: str, linked: bool) -> None:
    graph, analyses = analyze(tmp_path, source, net="export fn read(count: int32) -> int32:\n    return count\n")
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert (options.async_runtime, options.event_loop) == (linked, linked)


CONNECT = "Callable[string, int32, bool, string, Task[Result[TcpStream, NetError]]]"


@pytest.mark.parametrize(
    ("lines", "linked"),
    [
        (["cancel(net.connect('h', 80))", "cancel(net.listen('h', 80, shared=true))"], False),
        (["cancel('h' |> net.connect(80))"], False),
        (["let open = lambda port: int32 => net.connect('h', port)"], False),
        (["cancel(net.connect('h', 443, tls=true))"], True),
        (["cancel(net.connect('h', 443, true))"], True),
        (["let wanted = false", "cancel(net.connect('h', 443, tls=wanted))"], True),
        (["cancel(net.connect('h', 443, trust='ca.pem'))"], True),
        (["cancel(net.listen('h', 443, certificate='c.pem', key='k.pem'))"], True),
        (["cancel(net.listen('h', 443, false, 'c.pem'))"], True),
        ([f"let connect: {CONNECT} = net.connect"], True),
    ],
)
def test_only_a_program_that_can_ask_for_tls_links_openssl(tmp_path: Path, lines: list[str], linked: bool) -> None:
    graph, analyses = analyze(tmp_path, using(*lines))
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert (options.tls, options.event_loop) == (linked, True)


def test_the_form_of_a_call_does_not_depend_on_the_code_around_it(tmp_path: Path) -> None:
    source = (
        "from std.network.net import connect, NetError, TcpStream\n\neffect Ask:\n    fn port() -> int32:\n        ...\n\n"
        "fn asked() -> Task[Result[TcpStream, NetError]] & {Ask}:\n"
        "    let port = perform Ask.port()\n    return connect('h', port)\n\n"
        "fn made[T](value: T, port: int32 = 80) -> Task[Result[TcpStream, NetError]]:\n"
        "    return connect('h', port)\n\n"
        "class Client:\n    port: int32\n\n    fn new(port: int32) -> None:\n        self.port = port\n\n"
        "    async fn open(self) -> Result[TcpStream, NetError]:\n        let port = self.port\n        return await connect('h', port)\n\n"
        "fn use() -> None:\n    cancel(made(1))\n    cancel(Client(80).open())\n"
        "    handle cancel(asked()):\n        effect Ask.port():\n            return resume 80\n\n"
    )
    for call, linked in (("connect('h'", False), ("connect(tls=true, host='h', port=1 +", True)):
        text = source.replace("connect('h', port)", f"{call}, port)" if not linked else f"{call} port)")
        graph, analyses = analyze(tmp_path, text + SYNC)
        options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
        assert options.tls is linked, text
