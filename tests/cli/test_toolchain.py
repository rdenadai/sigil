"""Link-step commands: per-toolchain spelling, link flags, libuv discovery, and the async runtime request."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.main as main_module
from src import runtime_sources
from src.runtime_sources import RuntimeParts
from src.cli import command, toolchain
from src.cli.toolchain import LinkOptions, libuv_flags, link_command, openssl_flags
from src.runtime_build import cached_runtime_inputs

OPTIONS = LinkOptions(libs=("m", "ssl"), search=("/opt/lib",), args=("-Wl,--as-needed",))


def test_gcc_link_without_options_is_unchanged() -> None:
    assert link_command("cc", ["a.o", "b.o"], "out", LinkOptions(), platform="linux") == [
        "cc",
        "a.o",
        "b.o",
        "-Wl,--gc-sections",
        "-no-pie",
        "-lm",
        "-o",
        "out",
    ]


def test_gcc_link_spells_options_after_the_inputs() -> None:
    assert link_command("clang", ["a.o"], "out", OPTIONS, cflags=["-pthread"], platform="darwin") == [
        "clang",
        "-pthread",
        "a.o",
        "-L/opt/lib",
        "-lm",
        "-lssl",
        "-Wl,--as-needed",
        "-o",
        "out",
    ]


def test_msvc_link_uses_lib_names_and_linker_options() -> None:
    assert link_command("cl.exe", ["a.o", "rt.c"], "out", OPTIONS, platform="win32") == [
        "cl.exe",
        "/nologo",
        "a.o",
        "rt.c",
        "m.lib",
        "ssl.lib",
        "/Feout",
        "/link",
        "/LIBPATH:/opt/lib",
        "-Wl,--as-needed",
    ]


def test_runtime_cache_leaves_msvc_inputs_alone(tmp_path: Path) -> None:
    def refuse(command: list[str]) -> subprocess.CompletedProcess[str]:
        raise AssertionError(command)

    assert cached_runtime_inputs(["rt.c"], tmp_path, "cl.exe", refuse) == ["rt.c"]


def test_runtime_cache_compiles_with_the_requested_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    source = tmp_path / "rt.c"
    source.write_text("int value;\n")
    compiles: list[list[str]] = []

    def fake_run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        if "-o" in command:
            compiles.append(command)
            Path(command[command.index("-o") + 1]).write_text("")
        return subprocess.CompletedProcess(command, 0, "", "")

    first = cached_runtime_inputs([str(source)], tmp_path, "cc", fake_run, cflags=["-I/uv"])
    second = cached_runtime_inputs([str(source)], tmp_path, "cc", fake_run)

    flags = ["-fPIC", "-ffunction-sections", "-fdata-sections", "-c"]
    assert [command[1:-3] for command in compiles] == [["-I/uv", *flags], flags]
    assert first != second


def test_libuv_flags_come_from_pkg_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(toolchain, "which", lambda name: "/usr/bin/pkg-config")
    answers = {"--cflags": "-I/opt/uv/include\n", "--libs": "-L/opt/uv/lib -luv\n"}

    def fake_run(command: list[str], **_: object) -> SimpleNamespace:
        return SimpleNamespace(stdout=answers[command[1]])

    assert libuv_flags("cc", fake_run) == (["-I/opt/uv/include"], LinkOptions(args=("-L/opt/uv/lib", "-luv")))


def test_libuv_falls_back_to_the_plain_library(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(toolchain, "which", lambda name: "/usr/bin/pkg-config")

    def missing_package(command: list[str], **_: object) -> SimpleNamespace:
        raise subprocess.CalledProcessError(1, command)

    assert libuv_flags("cc", missing_package) == ([], LinkOptions(libs=("uv",)))
    monkeypatch.setattr(toolchain, "which", lambda name: None)
    assert libuv_flags("cc", missing_package) == ([], LinkOptions(libs=("uv",)))
    assert libuv_flags("cl.exe", missing_package) == ([], LinkOptions(libs=("uv",)))


def test_openssl_comes_from_pkg_config() -> None:
    answers = {"--cflags": "-I/opt/ssl/include\n", "--libs": "-L/opt/ssl/lib -lssl -lcrypto\n"}

    def fake_run(command: list[str], **_: object) -> SimpleNamespace:
        assert command[2] == "openssl >= 3"
        return SimpleNamespace(stdout=answers[command[1]])

    libraries = LinkOptions(args=("-L/opt/ssl/lib", "-lssl", "-lcrypto"))
    assert openssl_flags(fake_run) == (["-I/opt/ssl/include"], libraries)


@pytest.mark.parametrize("problem", [subprocess.CalledProcessError(1, "pkg-config"), FileNotFoundError("pkg-config")])
def test_a_missing_openssl_ends_the_build(problem: Exception, capsys: pytest.CaptureFixture[str]) -> None:
    # Programs from docs/examples/04-expert/21l-tls.sl need it.
    def fake_run(command: list[str], **_: object) -> SimpleNamespace:
        raise problem

    with pytest.raises(SystemExit) as stopped:
        openssl_flags(fake_run)
    assert stopped.value.code == 1
    message = capsys.readouterr().err
    assert message.startswith("Error: this program uses TLS or passwords, which need OpenSSL 3")
    assert "sudo apt install libssl-dev pkg-config" in message


def patch_toolchain(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_run_command(command: list[str], **_: object) -> SimpleNamespace:
        calls.append(command)
        if "-o" in command:
            Path(command[command.index("-o") + 1]).write_text("")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(main_module, "run_command", fake_run_command)
    monkeypatch.setattr(main_module, "c_compiler", lambda: "cc")
    monkeypatch.setattr(runtime_sources, "runtime_inputs", lambda: ["prebuilt.o"])
    monkeypatch.setattr(runtime_sources, "async_runtime_inputs", lambda: ["async.o"])
    monkeypatch.setattr(runtime_sources, "event_loop_inputs", lambda: ["uv_backend.o"])
    monkeypatch.setattr(runtime_sources, "file_runtime_inputs", lambda: ["files.o"])
    monkeypatch.setattr(runtime_sources, "libuv_flags", lambda compiler: (["-I/uv"], LinkOptions(args=("-luv",))))
    return calls


def test_async_runtime_adds_its_sources_and_the_event_loop_adds_libuv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = patch_toolchain(monkeypatch)
    user = LinkOptions(libs=("m",))
    link = main_module.link_program

    assert link(tmp_path / "p.o", tmp_path / "p", tmp_path, user, RuntimeParts(async_runtime=True, event_loop=True))
    assert link(tmp_path / "p.o", tmp_path / "p", tmp_path, user, RuntimeParts(async_runtime=True))
    assert link(tmp_path / "p.o", tmp_path / "p", tmp_path, user)

    platform = ["-Wl,--gc-sections", "-no-pie", "-lm"] if sys.platform.startswith("linux") else []
    output = ["-o", str(tmp_path / "p")]
    program = str(tmp_path / "p.o")
    assert calls == [
        ["cc", "-I/uv", program, "prebuilt.o", "async.o", "uv_backend.o", "files.o", "-lm", "-luv", *platform, *output],
        ["cc", program, "prebuilt.o", "async.o", "-lm", *platform, *output],
        ["cc", program, "prebuilt.o", "-lm", *platform, *output],
    ]


def test_tls_adds_its_source_and_openssl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = patch_toolchain(monkeypatch)
    monkeypatch.setattr(runtime_sources, "tls_runtime_inputs", lambda: ["tls.o"])
    monkeypatch.setattr(runtime_sources, "openssl_flags", lambda: (["-I/ssl"], LinkOptions(args=("-lssl", "-lcrypto"))))
    parts = RuntimeParts(async_runtime=True, event_loop=True, tls=True)

    assert main_module.link_program(tmp_path / "p.o", tmp_path / "p", tmp_path, LinkOptions(), parts)

    [command] = calls
    assert command[1:3] == ["-I/uv", "-I/ssl"]
    assert "tls.o" in command
    assert command.index("-luv") < command.index("-lssl")


def test_async_and_generator_runtimes_link_the_fibers_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Programs from docs/examples/04-expert/21b-generators.sl link the generator runtime.
    calls = patch_toolchain(monkeypatch)
    monkeypatch.setattr(runtime_sources, "async_runtime_inputs", lambda: ["fiber.o", "async.o"])
    monkeypatch.setattr(runtime_sources, "generator_runtime_inputs", lambda: ["fiber.o", "generator.o"])
    user = LinkOptions()

    assert main_module.link_program(tmp_path / "p.o", tmp_path / "p", tmp_path, user, RuntimeParts(generators=True))
    assert main_module.link_program(
        tmp_path / "p.o", tmp_path / "p", tmp_path, user, RuntimeParts(async_runtime=True, generators=True)
    )

    objects = [call[call.index(str(tmp_path / "p.o")) + 1 : call.index("-o")] for call in calls]
    assert [name for name in objects[0] if name.endswith(".o")] == ["prebuilt.o", "fiber.o", "generator.o"]
    assert [name for name in objects[1] if name.endswith(".o")] == ["prebuilt.o", "fiber.o", "async.o", "generator.o"]
    assert set(runtime_sources.ASYNC_RUNTIME_SOURCES) & set(runtime_sources.GENERATOR_RUNTIME_SOURCES) == set(
        runtime_sources.FIBER_RUNTIME_SOURCES
    )


LINK_FLAGS = ("--link-lib", "m", "--link-search", "/opt/lib", "--link-lib=ssl", "--link-arg=-Wl,--as-needed")


@pytest.mark.parametrize("build", ["sigilc", "sigil build", "sigil run"])
def test_link_flags_reach_the_link_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, build: str) -> None:
    calls = patch_toolchain(monkeypatch)
    source = tmp_path / "main.sl"
    source.write_text("fn main() -> None:\n    let x: int32 = 1\n")

    if build == "sigilc":
        assert main_module.main([str(source), *LINK_FLAGS]) == 0
    else:
        assert command.main([*build.split()[1:], *LINK_FLAGS, str(source)]) == 0

    link = calls[1]
    assert link[link.index("prebuilt.o") + 1 :][:4] == ["-L/opt/lib", "-lm", "-lssl", "-Wl,--as-needed"]


def test_check_accepts_link_flags_without_linking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = patch_toolchain(monkeypatch)
    source = tmp_path / "main.sl"
    source.write_text("fn main() -> None:\n    let x: int32 = 1\n")

    assert main_module.main([str(source), "--check", "--link-lib=missing"]) == 0
    assert calls == []


def test_async_runtime_sources_live_in_subfolders() -> None:
    runtime = Path(main_module.__file__).with_name("runtime")
    assert runtime_sources.async_runtime_inputs() == [str(runtime / "fiber/fiber.c"), str(runtime / "tasks/executor.c")]
    assert runtime_sources.event_loop_inputs() == [
        str(runtime / "tasks/uv_backend.c"),
        str(runtime / "std/files/io.c"),
        str(runtime / "std/network/net.c"),
        str(runtime / "std/network/listener.c"),
        str(runtime / "std/network/streams/streams.c"),
        str(runtime / "std/network/streams/reads.c"),
        str(runtime / "std/network/streams/writes.c"),
        str(runtime / "std/network/streams/secure.c"),
        str(runtime / "std/system/process.c"),
        str(runtime / "std/system/stop.c"),
        str(runtime / "std/network/http.c"),
    ]
    assert not set(runtime_sources.async_runtime_inputs()) & set(runtime_sources.runtime_inputs())
